"""Obsidian 等价保存与生成视图保护的隔离回归。"""

from copy import deepcopy
import json

import yaml

from test_atlas import AtlasTestSupport
from atlas_fs import file_state, state_of
from atlas_store import Library, collect_plan, init_plan, inspect_contents, reindex_plan, validate
from atlas_views import base_view


BASE = "collections/resources.base"


class IndentedDumper(yaml.SafeDumper):
    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)


def obsidian_save(text):
    document = yaml.safe_load(text)
    for view in document["views"]:
        view["order"] = [name.removeprefix("note.") for name in view["order"]]
    return yaml.dump(document, Dumper=IndentedDumper, allow_unicode=True, sort_keys=False, width=1000)


class BaseCompatibilityTests(AtlasTestSupport):
    def save_base(self, text):
        (self.library / BASE).write_bytes(text.encode("utf-8"))

    def legacy_state(self):
        path = self.library / ".atlas/state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["generated"][BASE].pop("base_semantics", None)
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def apply_data(self, data, name="plan"):
        self.assertEqual(data["conflicts"], [])
        return self.apply(self.write_json(name + ".json", data))

    def assert_base_conflict(self, data):
        self.assertTrue(any(row["path"] == BASE and row["kind"] == "generated_conflict"
                            for row in data["conflicts"]), data["conflicts"])

    def test_legacy_saved_base_allows_first_collect_and_new_type_view(self):
        self.init()
        self.legacy_state()
        self.save_base(obsidian_save(base_view([])))
        draft = self.write_json("first-draft.json", self.draft("first", "light", ["CLI"]))
        plan = collect_plan(self.library, draft)
        self.apply_data(plan)
        self.assertTrue((self.library / "编程/first/brief.md").is_file())
        views = yaml.safe_load((self.library / BASE).read_text(encoding="utf-8"))["views"]
        self.assertEqual([view["name"] for view in views], ["全部资源", "收藏", "类型 · CLI"])
        self.assertTrue(validate(self.library)["valid"])

    def test_equivalent_reindex_preserves_bytes_and_upgrades_state_on_apply(self):
        self.init()
        self.legacy_state()
        saved = "# 保留本地注释\r\n" + obsidian_save(base_view([])).replace("\n", "\r\n")
        self.save_base(saved)
        before = self.snapshot()
        plan = reindex_plan(self.library)
        self.assertEqual(self.snapshot(), before, "规划阶段写入了资料库")
        self.assertEqual(plan["conflicts"], [])
        self.assertFalse(any(row["path"] == BASE for row in plan["operations"]))
        guard = next(row for row in plan["guards"] if row["path"] == str(self.library / BASE))
        self.assertEqual(guard["snapshot"][""], file_state(saved.encode("utf-8")))
        self.apply_data(plan)
        self.assertEqual((self.library / BASE).read_bytes(), saved.encode("utf-8"))
        stored = Library(self.library).state["generated"][BASE]
        self.assertEqual(stored["fingerprint"], state_of(self.library / BASE))
        self.assertEqual(stored["base_semantics"]["version"], 1)

    def test_inspect_and_validate_accept_equivalent_legacy_base_without_writes(self):
        self.init()
        self.legacy_state()
        self.save_base(obsidian_save(base_view([])))
        before = self.snapshot()
        self.assertFalse(any(row["path"] == BASE for row in inspect_contents(self.library)["findings"]))
        self.assertTrue(validate(self.library)["valid"])
        self.assertEqual(self.snapshot(), before)

    def test_equivalent_save_can_return_to_generator_format(self):
        self.init()
        self.save_base(obsidian_save(base_view([])))
        self.apply_data(reindex_plan(self.library), "register-obsidian-save")
        self.save_base(base_view([]))
        plan = reindex_plan(self.library)
        self.assertEqual(plan["conflicts"], [])
        self.assertFalse(any(row["path"] == BASE for row in plan["operations"]))
        self.apply_data(plan, "register-generator-format")
        self.assertTrue(validate(self.library)["valid"])

    def test_property_aliases_are_limited_to_reference_positions(self):
        self.init()
        document = yaml.safe_load(obsidian_save(base_view([])))
        document["properties"] = {name.removeprefix("note."): value
                                  for name, value in document["properties"].items()}
        self.save_base(yaml.safe_dump(document, allow_unicode=True, sort_keys=True, default_flow_style=True))
        self.assertEqual(reindex_plan(self.library)["conflicts"], [])
        for section, key in (("formulas", "entry"), ("properties", "domain")):
            changed = deepcopy(document)
            if section == "formulas":
                changed[section][key] = "file.asLink(title)"
            else:
                changed[section][key]["displayName"] = "note.domain"
            self.save_base(yaml.safe_dump(changed, allow_unicode=True))
            with self.subTest(section=section):
                self.assert_base_conflict(reindex_plan(self.library))

    def test_semantic_changes_and_ambiguous_yaml_remain_conflicts(self):
        self.init()
        original = yaml.safe_load(base_view([]))
        variants = {}
        changed = deepcopy(original)
        changed["filters"]["and"][0] = 'file.ext == "md"'
        variants["filter"] = yaml.safe_dump(changed, allow_unicode=True)
        changed = deepcopy(original)
        changed["views"][0]["order"].reverse()
        variants["column_order"] = yaml.safe_dump(changed, allow_unicode=True)
        changed = deepcopy(original)
        changed["views"].reverse()
        variants["view_order"] = yaml.safe_dump(changed, allow_unicode=True)
        changed = deepcopy(original)
        changed["views"][0]["name"] = "自定义视图"
        variants["view_name"] = yaml.safe_dump(changed, allow_unicode=True)
        changed = deepcopy(original)
        changed["views"][0]["columnSize"] = {"note.domain": 250}
        variants["unknown_view_config"] = yaml.safe_dump(changed, allow_unicode=True)
        variants["duplicate_key"] = base_view([]) + "formulas: {entry: 'file.asLink(note.title)'}\n"
        variants["invalid_yaml"] = "views: [\n"
        variants["alias"] = base_view([]) + "extra: &value [1]\nextra2: *value\n"
        changed = deepcopy(original)
        changed["properties"]["domain"] = changed["properties"]["note.domain"]
        variants["duplicate_property_alias"] = yaml.safe_dump(changed, allow_unicode=True)
        for name, text in variants.items():
            with self.subTest(name=name):
                self.save_base(text)
                self.assert_base_conflict(reindex_plan(self.library))
                self.assertTrue(any(row["path"] == BASE for row in inspect_contents(self.library)["findings"]))
                self.assertFalse(validate(self.library)["valid"])

    def test_even_equivalent_edits_after_planning_keep_byte_guard(self):
        self.init()
        saved = obsidian_save(base_view([]))
        self.save_base(saved)
        plan = reindex_plan(self.library)
        self.assertEqual(plan["conflicts"], [])
        self.save_base(saved + "\n")
        state_before = (self.library / ".atlas/state.json").read_bytes()
        result = self.apply(self.write_json("stale.json", plan), ok=False)
        self.assertEqual(result["resources"]["new_mutations"], False)
        self.assertEqual((self.library / ".atlas/state.json").read_bytes(), state_before)
        self.assertEqual((self.library / BASE).read_bytes(), (saved + "\n").encode("utf-8"))

    def test_legacy_type_changes_use_verified_previous_template(self):
        self.init()
        resource = self.collect(self.draft("existing", "light", ["CLI"]))
        self.legacy_state()
        self.save_base(obsidian_save(base_view(["CLI"])))
        brief = resource / "brief.md"
        brief.write_text(brief.read_text(encoding="utf-8").replace("- CLI", "- Skill"), encoding="utf-8")
        plan = reindex_plan(self.library)
        self.apply_data(plan)
        views = yaml.safe_load((self.library / BASE).read_text(encoding="utf-8"))["views"]
        self.assertEqual(views[-1]["name"], "类型 · Skill")

    def test_unverifiable_legacy_base_and_other_generated_files_stay_protected(self):
        self.init()
        self.legacy_state()
        path = self.library / ".atlas/state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["generated"][BASE]["fingerprint"]["sha256"] = "0" * 64
        path.write_text(json.dumps(state), encoding="utf-8")
        self.save_base(obsidian_save(base_view([])))
        self.assert_base_conflict(reindex_plan(self.library))
        index = self.library / "INDEX.md"
        index.write_bytes(index.read_bytes().replace(b"\n", b"\r\n"))
        self.assertTrue(any(row["path"] == "INDEX.md" for row in reindex_plan(self.library)["conflicts"]))

    def test_disabling_equivalent_base_archives_exact_saved_bytes(self):
        self.init()
        self.legacy_state()
        saved = obsidian_save(base_view([]))
        self.save_base(saved)
        self.config["views"]["obsidian"] = False
        config = self.work / "disabled.yaml"
        config.write_text(yaml.safe_dump(self.config, allow_unicode=True), encoding="utf-8")
        plan = init_plan(self.library, config)
        self.apply_data(plan)
        self.assertFalse((self.library / BASE).exists())
        copies = list((self.library / ".atlas/backups").rglob("resources.base"))
        self.assertTrue(any(path.read_bytes() == saved.encode("utf-8") for path in copies))

    def test_explicit_rebuild_keeps_true_customization_in_backup(self):
        self.init()
        text = base_view([]).replace("全部资源", "自定义资源")
        self.save_base(text)
        plan = reindex_plan(self.library, preserve=[BASE])
        self.apply_data(plan)
        copies = list((self.library / ".atlas/backups").rglob("resources.base"))
        self.assertTrue(any(path.read_bytes() == text.encode("utf-8") for path in copies))

    def test_invalid_encoding_remains_reviewable_and_can_be_preserved(self):
        self.init()
        raw = b"\xff\xfe\x00invalid base"
        (self.library / BASE).write_bytes(raw)
        self.assert_base_conflict(reindex_plan(self.library))
        findings = inspect_contents(self.library)["findings"]
        self.assertTrue(any(row["path"] == BASE and row["kind"] == "generated_conflict" for row in findings))
        plan = reindex_plan(self.library, preserve=[BASE])
        self.apply_data(plan)
        copies = list((self.library / ".atlas/backups").rglob("resources.base"))
        self.assertTrue(any(path.read_bytes() == raw for path in copies))
