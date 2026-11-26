"""识别受管理 Obsidian Base 的等价保存，保留真实视图改动。"""

import yaml

from atlas_content import AtlasLoader, load_yaml
from atlas_fs import AtlasError, checked, digest, file_state
from atlas_views import base_view


_YAML = "tag:yaml.org,2002:"
_SCALARS = {_YAML + name for name in ("str", "null", "bool", "int", "float", "timestamp")}


def is_managed_base(name, role):
    return role == "navigation" and name.endswith("/resources.base")


def read_base(path, expected):
    raw = checked(path).read_bytes()
    if file_state(raw) != expected:
        raise AtlasError(f"读取时文件已变化 {path}")
    try:
        return raw.decode("utf-8")
    except UnicodeError:
        return None


def _property_name(value):
    if value.startswith("note."):
        short = value[5:]
        if short and "." not in short and short not in {"file", "formula", "note", "this"}:
            return short
    return value


def _canonical(node, path=()):
    if isinstance(node, yaml.ScalarNode) and node.tag in _SCALARS:
        value = node.value
        if node.tag == _YAML + "str" and path == ("views", "*", "order", "*"):
            value = _property_name(value)
        # 保留标量类型和值，避免将布尔值、数字或表达式字符串误判为相同。
        return [node.tag, value]
    if isinstance(node, yaml.SequenceNode) and node.tag == _YAML + "seq":
        return [node.tag, [_canonical(item, (*path, "*")) for item in node.value]]
    if isinstance(node, yaml.MappingNode) and node.tag == _YAML + "map":
        values = {}
        for key, value in node.value:
            if not isinstance(key, yaml.ScalarNode) or key.tag != _YAML + "str":
                raise ValueError("Base 字段名必须为字符串")
            name = _property_name(key.value) if path == ("properties",) else key.value
            if name in values:
                raise ValueError("Base 存在重复字段或属性别名")
            values[name] = _canonical(value, (*path, name))
        return [node.tag, sorted(values.items())]
    raise ValueError("无法识别 Base YAML 结构")


def base_semantics(text):
    """只放宽 YAML 呈现和明确属性引用位置；解析不明时保持冲突。"""
    if text is None:
        return None
    try:
        node = yaml.compose(text, Loader=AtlasLoader)
        if not isinstance(node, yaml.MappingNode):
            return None
        return {"version": 1, "sha256": digest(_canonical(node))}
    except (AtlasError, yaml.YAMLError, ValueError, RecursionError):
        return None


def unchanged_base(text, previous):
    current = base_semantics(text)
    if current is None:
        return False
    if "base_semantics" in previous:
        return current == previous["base_semantics"]

    # 旧库只有字节指纹。逆推当前生成器唯一可变的类型列表，先证明
    # 重建候选就是已登记的旧版本，再比较完整语义，不能直接采信现有文件。
    try:
        document = load_yaml(text, "Obsidian Base")
        views = document["views"]
        if not isinstance(views, list) or len(views) < 2:
            return False
        kinds = []
        for view in views[2:]:
            name = view["name"]
            if not isinstance(name, str) or not name.startswith("类型 · "):
                return False
            kinds.append(name[len("类型 · "):])
        candidate = base_view(kinds)
        return (file_state(candidate.encode("utf-8")) == previous.get("fingerprint")
                and current == base_semantics(candidate))
    except (AtlasError, KeyError, TypeError, RecursionError):
        return False
