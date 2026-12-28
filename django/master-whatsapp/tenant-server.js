import http from 'node:http';
import fs from 'node:fs/promises';
import crypto from 'node:crypto';
import makeWASocket, * as Baileys from '@whiskeysockets/baileys';
const { DisconnectReason, useMultiFileAuthState } = Baileys;
import pino from 'pino';
import { loggerOptions, classify } from './logging.js';
import QRCode from 'qrcode';

const secret=process.env.MASTER_WHATSAPP_GATEWAY_TOKEN || '';
const callback='http://web:8000/webhooks/tenant-whatsapp/';
const root='/app/session/tenant';
const sessions=new Map();
const sendsInFlight=new Map();
const logger=pino(loggerOptions);
// Baileys pode rejeitar promessas soltas (ex.: pedido de reenvio recusado com bad-request).
// No Node 22 isso derrubaria o processo e todas as conexões: registra e segue.
process.on('unhandledRejection',error=>{logger.error({...classify(error)},'Unhandled WhatsApp rejection');});

const jidPattern=/^\d{10,20}@(s\.whatsapp\.net|lid)$/;
const phonePattern=/^\d{10,20}$/;
const textOf=m=>m?.conversation || m?.extendedTextMessage?.text || m?.ephemeralMessage?.message?.conversation || '';
const reply=(res,code,data)=>{res.writeHead(code,{'Content-Type':'application/json','Cache-Control':'no-store'});res.end(JSON.stringify(data));};
const fileOf=id=>`${root}/${id}/pending.json`;
const withTimeout=(promise,ms)=>Promise.race([promise,new Promise((_,reject)=>setTimeout(()=>reject(new Error('Timed Out')),ms))]);
const FAILURES={
  'connection-closed':'A conexão com o WhatsApp caiu durante o envio. O sistema tenta de novo quando reconectar.',
  'timeout':'O WhatsApp demorou demais para responder. O sistema tenta de novo.',
  'rate-limit':'O WhatsApp limitou os envios deste número por enquanto. Aguarde antes de enviar mais.',
  'not-authorized':'O WhatsApp recusou o envio deste número (sessão sem autorização). Reconecte pelo QR code.',
  'forbidden':'O WhatsApp recusou o envio deste número. Verifique no celular se a conta tem alguma restrição.',
  'crypto-session':'Falha de criptografia com este contato. O sistema tenta de novo; se persistir, reconecte pelo QR code.',
  'network':'Falha de rede entre o servidor e o WhatsApp. O sistema tenta de novo.',
};
async function save(session){await fs.mkdir(`${root}/${session.id}`,{recursive:true});await fs.writeFile(fileOf(session.id),JSON.stringify(session.pending),{mode:0o600});}
async function flush(session){
  if(session.flushing || !secret || !session.pending.length)return;
  session.flushing=true;
  try{while(session.pending.length){
    try{
      const response=await fetch(callback,{method:'POST',redirect:'manual',headers:{Authorization:`Bearer ${secret}`,'Content-Type':'application/json',Host:'web:8000','X-Forwarded-Proto':'https'},body:JSON.stringify({tenant_id:session.id,...session.pending[0]}),signal:AbortSignal.timeout(8000)});
      if(!response.ok){session.error=`Django recusou o callback (HTTP ${response.status}).`;break;}
      session.pending.shift();await save(session);session.error='';
    }catch(error){session.error='Sem conexão com o Django para receber respostas.';logger.warn({error,id:session.id},'Tenant callback failed');break;}
  }}finally{session.flushing=false;}
}
async function getSession(id){
  if(!sessions.has(id)){
    let pending=[];try{pending=JSON.parse(await fs.readFile(fileOf(id),'utf8'));if(!Array.isArray(pending))pending=[];}catch{}
    sessions.set(id,{id,pending,state:'disconnected',qr:null,socket:null,timer:null,flushing:false,error:'',lastError:'',failures:0,qrCount:0});
  }
  return sessions.get(id);
}
// O WhatsApp recusa (erro 405) sessões que anunciam uma versão antiga do WhatsApp Web, e aí o QR nunca aparece.
// Busca a versão atual (com cache de 6 h) e usa um navegador conhecido.
let waVersion=null,waVersionAt=0;
async function currentVersion(){
  if(waVersion&&Date.now()-waVersionAt<6*3600e3)return waVersion;
  for(const fetcher of [Baileys.fetchLatestWaWebVersion,Baileys.fetchLatestBaileysVersion]){
    if(typeof fetcher!=='function')continue;
    try{const {version}=await fetcher({});if(Array.isArray(version)&&version.length===3){waVersion=version;waVersionAt=Date.now();return version;}}
    catch(error){logger.warn({error},'Could not fetch WhatsApp Web version');}
  }
  return waVersion||undefined;
}
const REASONS={401:'A sessão foi encerrada no celular. Gere um novo QR.',403:'O WhatsApp bloqueou esta conexão.',405:'O WhatsApp recusou a conexão (versão). Tente gerar o QR de novo.',
  408:'O QR expirou sem leitura. Gere um novo QR.',411:'Este número já está conectado em outro aparelho.',428:'Conexão encerrada pelo WhatsApp.',
  440:'Este WhatsApp foi conectado em outro lugar.',500:'Erro no WhatsApp. Gerando nova conexão.',503:'WhatsApp indisponível no momento.',515:'Reiniciando a conexão.'};
async function connect(session){
  if(!secret || session.socket || session.state==='connecting')return;
  clearTimeout(session.timer);session.state='connecting';session.qr=null;
  const authDir=`${root}/${session.id}/auth`;
  await fs.mkdir(authDir,{recursive:true});
  const {state,saveCreds}=await useMultiFileAuthState(authDir);
  const version=await currentVersion();
  const browser=Baileys.Browsers?.ubuntu?Baileys.Browsers.ubuntu('Chrome'):['ApPlanner','Chrome','22.0'];
  const socket=makeWASocket({auth:state,logger,printQRInTerminal:false,syncFullHistory:false,markOnlineOnConnect:false,browser,...(version?{version}:{})});
  session.socket=socket;
  socket.ev.on('creds.update',saveCreds);
  socket.ev.on('connection.update',async update=>{
    if(session.socket!==socket)return;
    if(update.qr){session.qr=await QRCode.toDataURL(update.qr,{margin:2,width:320});session.state='qr';session.lastError='';session.qrCount=(session.qrCount||0)+1;}
    if(update.connection==='open'){session.state='connected';session.qr=null;session.failures=0;session.qrCount=0;session.lastError='';}
    if(update.connection==='close'){
      session.socket=null;session.qr=null;session.state='disconnected';
      const reason=update.lastDisconnect?.error?.output?.statusCode;
      session.lastError=REASONS[reason]||(reason?`Conexão encerrada (código ${reason}).`:'Conexão encerrada.');
      logger.warn({id:session.id,reason},'Tenant WhatsApp connection closed');
      const registered=Boolean(state.creds?.registered);
      if(reason===DisconnectReason.loggedOut||reason===403){
        await fs.rm(authDir,{recursive:true,force:true});return;
      }
      if(reason===405){waVersion=null;}
      session.failures=(session.failures||0)+1;
      // Sem leitura do QR por muito tempo, ou falhas seguidas antes de conectar: para e espera um novo "Conectar".
      if(!registered&&((session.qrCount||0)>=6||session.failures>=5)){
        await fs.rm(authDir,{recursive:true,force:true});session.failures=0;session.qrCount=0;
        session.lastError=session.lastError+' Clique em "Conectar / gerar QR" para tentar de novo.';return;
      }
      const wait=reason===DisconnectReason.restartRequired?200:Math.min(30000,3000*session.failures);
      session.state='reconnecting';
      session.timer=setTimeout(()=>connect(session).catch(error=>{session.state='disconnected';logger.warn({error},'Reconnect failed');}),wait);
    }
  });
  socket.ev.on('messages.upsert',async({messages,type})=>{
    if(type!=='notify')return;
    for(const m of messages){
      const from=[m.key?.remoteJidAlt,m.key?.remoteJid].find(j=>jidPattern.test(j||'')&&j.endsWith('@s.whatsapp.net'))||m.key?.remoteJid;
      if(m.key?.fromMe||!jidPattern.test(from||'')||!m.key?.id)continue;
      session.pending.push({from,id:m.key.id,name:m.pushName||'',text:textOf(m.message)});await save(session);
    }
    await flush(session);
  });
  socket.ev.on('messages.update',async updates=>{
    for(const {key,update} of updates){
      const code=Number(update?.status);
      // 0 erro, 2 recebida pelo servidor do WhatsApp, 3 entregue no celular, 4+ lida.
      if(!key?.fromMe||!key.id||!jidPattern.test(key.remoteJid||'')||!Number.isFinite(code)||code===1)continue;
      const status=code===0?'failed':code===2?'server':code===3?'delivered':code>=4?'read':'';
      if(!status)continue;
      session.pending.push({event:'receipt',to:key.remoteJid,id:key.id,status});await save(session);
    }
    await flush(session);
  });
}
http.createServer(async(req,res)=>{
  const supplied=req.headers.authorization||'',expected=`Bearer ${secret}`;
  if(!secret||supplied.length!==expected.length||!crypto.timingSafeEqual(Buffer.from(supplied),Buffer.from(expected)))return reply(res,403,{error:'Acesso negado.'});
  const match=/^\/tenant\/([1-9]\d{0,9})\/(status|connect|disconnect|send|check)$/.exec(req.url||'');
  if(!match)return reply(res,404,{error:'Rota não encontrada.'});
  const session=await getSession(match[1]);
  try{
    if(req.method==='GET'&&match[2]==='status')return reply(res,200,{state:session.state,qr:session.qr,pending:session.pending.length,callbackError:session.error,lastError:session.lastError});
    if(req.method==='GET'&&match[2]==='check'){
      // Diagnóstico sem enviar nada: consulta o próprio número no WhatsApp.
      if(session.state!=='connected'||!session.socket)return reply(res,200,{state:session.state,lookup:'not-connected',lastError:session.lastError});
      const me=String(session.socket.user?.id||'').split(':')[0].split('@')[0];
      try{const [result]=await withTimeout(session.socket.onWhatsApp(`${me}@s.whatsapp.net`),8000);
        return reply(res,200,{state:session.state,lookup:result?.exists?'ok':'not-found',me:me?'…'+me.slice(-4):''});}
      catch(error){const info=classify(error);return reply(res,200,{state:session.state,lookup:info.kind,status:info.status||null,me:me?'…'+me.slice(-4):''});}
    }
    if(req.method==='POST'&&match[2]==='connect'){
      // "Conectar" de novo com uma sessão travada (sem QR e sem conexão) recomeça do zero.
      if(session.socket&&session.state!=='connected'&&!session.qr){try{session.socket.end?.(undefined);}catch{} session.socket=null;session.state='disconnected';}
      clearTimeout(session.timer);session.failures=0;session.qrCount=0;
      await connect(session);return reply(res,200,{state:session.state});
    }
    if(req.method==='POST'&&match[2]==='disconnect'){
      clearTimeout(session.timer);const active=session.socket;session.socket=null;session.state='disconnected';session.qr=null;
      if(active)await active.logout().catch(()=>{});
      await fs.rm(`${root}/${session.id}/auth`,{recursive:true,force:true});return reply(res,200,{state:session.state});
    }
    if(req.method==='POST'&&match[2]==='send'){
      if(session.state!=='connected'||!session.socket)return reply(res,409,{error:'Conecte o WhatsApp antes de enviar.'});
      let body='';for await(const chunk of req){body+=chunk;if(body.length>8192)return reply(res,413,{error:'Mensagem muito longa.'});}
      const data=JSON.parse(body),to=String(data.to||'');
      const jid=jidPattern.test(to)?to:phonePattern.test(to)?`${to}@s.whatsapp.net`:'';
      if(!jid||typeof data.text!=='string'||!data.text.trim()||data.text.length>4096)return reply(res,400,{error:'Destinatário ou texto inválido.'});
      const key=data.idempotencyKey;
      if(key!==undefined&&(typeof key!=='string'||!/^[a-zA-Z0-9_-]{1,120}$/.test(key)))return reply(res,400,{error:'Chave de envio inválida.'});
      const hash=key?crypto.createHash('sha256').update(`${session.id}:${key}`).digest('hex'):'';
      const digest=crypto.createHash('sha256').update(JSON.stringify({to:jid,text:data.text})).digest('hex');
      const send=async()=>{
        const directory=`${root}/${session.id}/flow-receipts`,filename=key?`${directory}/${hash}.json`:'';
        if(filename){try{
          const saved=JSON.parse(await fs.readFile(filename,'utf8'));
          if(saved.digest!==digest)throw new Error('Chave reutilizada com conteúdo diferente.');
          return saved.result;
        }catch(error){if(error.code!=='ENOENT')throw error;}}
        let recipient=jid;
        if(jid.endsWith('@s.whatsapp.net')){
          // Celulares do Brasil: a conta pode estar registrada com ou sem o 9 na frente.
          const digits=jid.split('@')[0],options=[digits];
          if(/^55\d{2}9\d{8}$/.test(digits))options.push(digits.slice(0,4)+digits.slice(5));
          else if(/^55\d{2}[6-9]\d{7}$/.test(digits))options.push(digits.slice(0,4)+'9'+digits.slice(4));
          let found=null,lookupFailed=false;
          for(const option of options){
            try{
              const [result]=await withTimeout(session.socket.onWhatsApp(`${option}@s.whatsapp.net`),6000);
              if(result?.exists){found=result;break;}
            }catch(error){lookupFailed=true;logger.warn({id:session.id,...classify(error)},'Tenant number lookup failed');}
          }
          // A consulta do número falhou (não é "não existe"): tenta enviar direto para o número informado.
          if(!found&&!lookupFailed)throw new Error('Número não encontrado no WhatsApp.');
          recipient=found?.jid||jid;
        }
        const sent=await withTimeout(session.socket.sendMessage(recipient,{text:data.text},key?{messageId:hash.slice(0,32).toUpperCase()}:undefined),12000);
        if(!sent?.key?.id)throw new Error('Envio não confirmado.');
        // SHA-256 do texto exatamente como entrou no envio: o sistema compara com o que gerou.
        const result={id:sent.key.id,to:recipient,sha256:crypto.createHash('sha256').update(data.text,'utf8').digest('hex')};
        if(filename){
          await fs.mkdir(directory,{recursive:true,mode:0o700});
          const temp=filename+'.'+crypto.randomUUID()+'.tmp';
          await fs.writeFile(temp,JSON.stringify({digest,result}),{mode:0o600});await fs.rename(temp,filename);
        }
        return result;
      };
      if(!key)return reply(res,200,await send());
      if(sendsInFlight.has(hash)){
        const active=sendsInFlight.get(hash);
        if(active.digest!==digest)throw new Error('Chave reutilizada com conteúdo diferente.');
        return reply(res,200,await active.promise);
      }
      const promise=send();sendsInFlight.set(hash,{digest,promise});
      try{return reply(res,200,await promise);}finally{sendsInFlight.delete(hash);}
    }
    return reply(res,405,{error:'Método não permitido.'});
  }catch(error){
    if(error?.message==='Número não encontrado no WhatsApp.')return reply(res,422,{error:'Este número não tem WhatsApp (conferido com e sem o 9).'});
    const info=classify(error);
    logger.error({id:session.id,state:session.state,...info},'Tenant gateway error');
    return reply(res,info.kind==='rate-limit'?429:503,{error:FAILURES[info.kind]||`Falha no WhatsApp (${info.kind}${info.status?' '+info.status:''}). O sistema tenta de novo.`,kind:info.kind});}
}).listen(3100,'0.0.0.0');
try{for(const id of await fs.readdir(root)){if(!/^\d+$/.test(id))continue;const session=await getSession(id);try{await fs.access(`${root}/${id}/auth/creds.json`);await connect(session);}catch{}}}catch{}
setInterval(()=>{for(const session of sessions.values())flush(session).catch(()=>{});},5000).unref();
