// Browser requests stay same-origin. The Next.js route handler proxies to the
// FastAPI service, avoiding hostname/CORS differences between localhost and LAN.
const BASE='/api';
export function token(){return typeof window==='undefined'?null:localStorage.getItem('token')}
export async function api<T>(path:string,init:RequestInit={}):Promise<T>{const response=await fetch(`${BASE}${path}`,{...init,headers:{'content-type':'application/json',...(token()?{authorization:`Bearer ${token()}`}:{ }),...init.headers}});const body=await response.json();if(!response.ok)throw new Error(body.error?.message??'Request failed');return body}
