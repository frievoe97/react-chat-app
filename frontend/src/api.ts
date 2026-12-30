export class ApiError extends Error {
  constructor(public status:number,message:string) {super(message)}
}

const unauthorized = new Set<() => void>();

export function onUnauthorized(listener: () => void) {
  unauthorized.add(listener);
  return () => { unauthorized.delete(listener); };
}

export async function api<T>(path:string,method="GET",body?:unknown):Promise<T> {
  const response=await fetch("/api"+path,{method,credentials:"same-origin",headers:body!==undefined?{"Content-Type":"application/json"}:{},body:body!==undefined?JSON.stringify(body):undefined});
  if(!response.ok){
    if(response.status===401 && !path.startsWith("/auth/") && !(path==="/me" && method==="GET")){
      unauthorized.forEach(listener => listener());
    }
    let message="Request failed. Please try again.";
    try {const data=await response.json();if(typeof data.detail==="string")message=data.detail;else if(Array.isArray(data.detail))message=data.detail.map((e:{msg:string})=>e.msg).join("; ")}catch{/* fallback */}
    throw new ApiError(response.status,message);
  }
  return response.json() as Promise<T>;
}
export function errorText(error:unknown):string {return error instanceof Error?error.message:"Something went wrong."}
