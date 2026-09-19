import {NextRequest,NextResponse} from 'next/server';

const upstream=(process.env.API_INTERNAL_URL??'http://127.0.0.1:8000/api').replace(/\/$/,'');

async function proxy(request:NextRequest,{params}:{params:Promise<{path:string[]}>}){
  const {path}=await params;
  const url=new URL(`${upstream}/${path.join('/')}`);
  request.nextUrl.searchParams.forEach((value,key)=>url.searchParams.append(key,value));

  try{
    const response=await fetch(url,{
      method:request.method,
      headers:{
        'content-type':request.headers.get('content-type')??'application/json',
        ...(request.headers.get('authorization')?{authorization:request.headers.get('authorization')!}:{}),
        ...(request.headers.get('x-request-id')?{'x-request-id':request.headers.get('x-request-id')!}:{}),
      },
      body:['GET','HEAD'].includes(request.method)?undefined:await request.text(),
      cache:'no-store',
    });
    return new NextResponse(response.body,{status:response.status,headers:{'content-type':response.headers.get('content-type')??'application/json'}});
  }catch{
    return NextResponse.json({error:{code:'api_unavailable',message:'The broker API is offline. Start it on port 8000.'}},{status:503});
  }
}

export const dynamic='force-dynamic';
export const GET=proxy;
export const POST=proxy;
export const PATCH=proxy;
export const PUT=proxy;
export const DELETE=proxy;
