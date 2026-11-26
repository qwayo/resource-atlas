let pending;
function validateCatalog(data){
 const arrays=data&&[data.resources,data.domains,data.types].every(Array.isArray);
 const resources=arrays&&data.resources.every(resource=>resource&&typeof resource.id==="string"&&typeof resource.title==="string"&&typeof resource.domain==="string"&&Array.isArray(resource.types)&&Array.isArray(resource.tags)&&resource.documents&&typeof resource.documents.brief==="string");
 if(!resources)throw new Error("资料目录格式不完整，请重新读取。");
 return data;
}
export async function loadCatalog(){if(!pending)pending=fetch("./library/index.json").then(response=>{if(!response.ok)throw new Error("资料目录暂时无法读取");return response.json();}).then(validateCatalog).catch(error=>{pending=null;throw error;});return pending;}
export function documentURL(path){const root=new URL("./library/",document.baseURI);const url=new URL(path,document.baseURI);if(url.origin!==root.origin||!url.pathname.startsWith(root.pathname))throw new Error("文件不在当前资料库中");return url;}
export function shortDate(value){if(!value)return "日期未知";const match=String(value).match(/^\d{4}-(\d{2})-(\d{2})/);return match?match[1]+" / "+match[2]:String(value);}
