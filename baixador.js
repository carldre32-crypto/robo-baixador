// ROBÔ 1 — BAIXADOR DE FOTOS DO WHATSAPP (várias pessoas)
// Ao abrir: baixa TODAS as fotos de hoje de cada conversa da lista.
// Depois continua ligado e baixa cada foto nova que chegar.
// Cada pessoa tem sua pasta e sua própria numeração (0001, 0002...).

const { Client, LocalAuth } = require('whatsapp-web.js');
const qrcode = require('qrcode-terminal');
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

// FILA: uma foto de cada vez, em ordem (evita baixar a mesma foto 2x)
let fila = Promise.resolve();
function naFila(tarefa) {
  fila = fila.then(tarefa).catch(e => console.log('⚠️ ', e.message));
  return fila;
}

// ====== CONFIGURE AQUI ======
// "conversa" = nome EXATO como aparece no WhatsApp
// "pasta"    = nome da pasta onde as fotos dessa pessoa vão ficar
// Para incluir mais alguém, copie uma linha e mude os nomes.
// Quer as fotos de várias pessoas JUNTAS numa pasta só? Use o mesmo "pasta" nelas:
//   { conversa: 'Mãe', pasta: 'entregas' },
//   { conversa: 'Pai', pasta: 'entregas' },
// A numeração continua uma só (0001, 0002...) e o nome de quem mandou vai no nome da foto.
let CONVERSAS = [
  { conversa: 'Mae', pasta: 'entregas' },
  { conversa: 'Reinaldo Pai', pasta: 'entregas' },
];
// Se existir o arquivo conversas.json nesta pasta, ele vale no lugar da lista acima.
// Assim o ATUALIZAR.bat pode trazer versões novas sem apagar as conversas que você configurou.
// Exemplo de conversas.json:
// [ { "conversa": "Mãe", "pasta": "mae" }, { "conversa": "Pai", "pasta": "pai" } ]
try {
  const arq = path.join(__dirname, 'conversas.json');
  if (fs.existsSync(arq)) { CONVERSAS = JSON.parse(fs.readFileSync(arq, 'utf8')); console.log('📋 Conversas lidas do conversas.json'); }
} catch (e) { console.log('⚠️  conversas.json com erro, usando a lista do baixador.js:', e.message); }
const PASTA_BASE = path.join(__dirname, 'fotos');
const REVARRER_DIA_MIN = 10;   // a cada quantos minutos confere o dia inteiro de novo
const LIMITE_MENSAGENS = 1500; // quantas mensagens olhar pra trás em cada conversa
// ============================

// Data no formato AAAA-MM-DD (cada dia ganha sua própria pasta)
function dataDe(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
const hojeStr = () => dataDe(new Date());

const pessoas = {}; // chave = id da conversa no WhatsApp
function prepararPessoa(cfg, chatId) {
  pessoas[chatId] = { cfg, dias: {} };
  return pessoas[chatId];
}

// Pasta e registro de uma pessoa num dia (cria na primeira foto do dia)
// Várias conversas podem usar a MESMA pasta (ex.: pai, mãe e tia na pasta "entregas").
// Por isso o estado fica guardado por pasta+dia, compartilhado entre elas.
const ESTADOS = {};
function estadoDoDia(p, dia) {
  if (p.dias[dia]) return p.dias[dia];
  const chave = `${dia}/${p.cfg.pasta}`;
  if (ESTADOS[chave]) return (p.dias[dia] = ESTADOS[chave]);
  const pastaPessoa = path.join(PASTA_BASE, dia, p.cfg.pasta);
  const pastaEntrada = path.join(pastaPessoa, 'entrada');
  fs.mkdirSync(pastaEntrada, { recursive: true });
  const arqRegistro = path.join(pastaPessoa, 'registro.json');
  const registro = fs.existsSync(arqRegistro)
    ? JSON.parse(fs.readFileSync(arqRegistro, 'utf8'))
    : { pessoa: p.cfg.conversa, proximo: 1, fotos: [] };
  p.dias[dia] = {
    pastaEntrada, arqRegistro, registro,
    jaBaixadas: new Set(registro.fotos.map(f => f.id)),
    hashes: new Set(registro.fotos.map(f => f.hash).filter(Boolean)),
    midias: new Set(registro.fotos.map(f => f.midia).filter(Boolean)),
  };
  ESTADOS[chave] = p.dias[dia];
  return p.dias[dia];
}

function limparNome(txt) {
  return (txt || '')
    .normalize('NFD').replace(/[̀-ͯ]/g, '')
    .replace(/[^a-zA-Z0-9 ._-]/g, '')
    .trim().replace(/\s+/g, '-')
    .slice(0, 40);
}

async function baixar(p, msg) {
  if (!msg.hasMedia || msg.type !== 'image') return;
  // Só fotos de HOJE. A pasta é a do dia em que a foto foi enviada,
  // então depois da meia-noite as fotos novas já vão para a pasta do dia novo.
  const dia = dataDe(new Date(msg.timestamp * 1000));
  if (dia !== hojeStr()) return;
  const e = estadoDoDia(p, dia);

  // usa só o código único da mensagem (o WhatsApp às vezes muda o resto do id)
  const id = msg.id.id;
  if (e.jaBaixadas.has(id)) return;

  // Impressão digital do arquivo que o próprio WhatsApp dá para cada foto.
  // A mesma foto aparece às vezes como 2 mensagens; com isso ela só baixa 1 vez.
  const midia = (msg._data && msg._data.filehash) || msg.mediaKey || null;
  if (midia && e.midias.has(midia)) { e.jaBaixadas.add(id); return; }

  // Tenta baixar até 4 vezes (foto recém-chegada às vezes ainda não está pronta)
  let media = null;
  for (let t = 1; t <= 4 && !media; t++) {
    try { media = await msg.downloadMedia(); } catch (err) { media = null; }
    if (!media) await new Promise(r => setTimeout(r, 3000 * t));
  }
  if (!media) {
    console.log(`⚠️  [${p.cfg.pasta}] foto das ${new Date(msg.timestamp * 1000).toLocaleTimeString()} não baixou, tento de novo na próxima varredura.`);
    return;
  }

  // Evita foto repetida pelo conteúdo (mesmo que venha com outro id)
  const hash = crypto.createHash('md5').update(media.data).digest('hex');
  if (e.hashes.has(hash)) { e.jaBaixadas.add(id); return; }

  const num = String(e.registro.proximo).padStart(4, '0');
  const d = new Date(msg.timestamp * 1000);
  const hora = `${String(d.getHours()).padStart(2, '0')}h${String(d.getMinutes()).padStart(2, '0')}`;
  // Se a pasta é dividida entre várias conversas, o nome de quem mandou entra no arquivo
  const dividida = CONVERSAS.filter(c => c.pasta === p.cfg.pasta).length > 1;
  const legenda = limparNome([dividida ? p.cfg.conversa : '', msg.body || ''].filter(Boolean).join(' - '));
  const nomeArq = `${num}_${hora}${legenda ? '_' + legenda : ''}.jpg`;

  fs.writeFileSync(path.join(e.pastaEntrada, nomeArq), Buffer.from(media.data, 'base64'));

  e.registro.fotos.push({ id, hash, midia, numero: num, hora, legenda: msg.body || '', de: p.cfg.conversa, arquivo: nomeArq });
  e.registro.proximo++;
  e.jaBaixadas.add(id);
  e.hashes.add(hash);
  if (midia) e.midias.add(midia);
  fs.writeFileSync(e.arqRegistro, JSON.stringify(e.registro, null, 2));
  console.log(`✅ [${dia}/${p.cfg.pasta}] ${nomeArq}`);
}

// Usa o Chrome ou o Edge que já estão instalados no PC (não precisa baixar outro)
const NAVEGADORES = [
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
  'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
  path.join(process.env.LOCALAPPDATA || '', 'Google\\Chrome\\Application\\chrome.exe'),
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
];
const navegador = NAVEGADORES.find(p => fs.existsSync(p));
if (navegador) console.log(`🌐 Usando: ${navegador}`);

const client = new Client({
  authStrategy: new LocalAuth(), // login fica salvo
  puppeteer: {
    ...(navegador ? { executablePath: navegador } : {}),
    protocolTimeout: 600000, // espera até 10 min (WhatsApp com muitas conversas demora)
  },
});

const esperar = ms => new Promise(r => setTimeout(r, ms));

async function pegarConversas() {
  for (let tentativa = 1; tentativa <= 3; tentativa++) {
    try {
      return await client.getChats();
    } catch (e) {
      console.log(`⏳ WhatsApp ainda carregando (tentativa ${tentativa}/3), esperando 30s...`);
      await esperar(30000);
    }
  }
  throw new Error('Não consegui carregar as conversas. Feche e rode npm start de novo.');
}

// Se o WhatsApp desconectar, o robô fecha e o "INICIAR ROBOS.bat" abre ele de novo em 10 s.
// Se a sessão continuar válida ele reconecta sozinho; se ela tiver sido desconectada
// pelo celular, aparece um QR Code novo nesta janela.
client.on('disconnected', async motivo => {
  console.log(`\n🔌 WhatsApp desconectou (${motivo}). Reiniciando o robô...`);
  try { await client.destroy(); } catch (e) {}
  process.exit(1);
});
client.on('auth_failure', () => {
  console.log('\n🔌 O login do WhatsApp falhou. Reiniciando para gerar um QR Code novo...');
  process.exit(1);
});

client.on('qr', qr => {
  console.log('Escaneie este QR Code com o WhatsApp (Aparelhos conectados):');
  qrcode.generate(qr, { small: true });
});

client.on('ready', async () => {
  console.log('Conectado! Esperando o WhatsApp sincronizar (20s)...');
  await esperar(20000);
  console.log('Procurando as conversas...');
  let chats;
  try { chats = await pegarConversas(); }
  catch (e) { return console.log('❌ ' + e.message); }

  if (!CONVERSAS.length) {
    console.log('❌ Nenhuma conversa configurada! Crie o arquivo conversas.json (veja o exemplo no baixador.js) ou preencha a lista CONVERSAS.');
  }
  for (const cfg of CONVERSAS) {
    const norm = t => (t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/\s+/g, ' ').trim().toLowerCase();
    // 1º nome exato; 2º ignorando maiúsculas, acentos e espaços a mais
    const chat = chats.find(c => c.name === cfg.conversa) || chats.find(c => norm(c.name) === norm(cfg.conversa));
    if (!chat) {
      console.log(`❌ Não achei a conversa "${cfg.conversa}". (o WhatsApp devolveu ${chats.length} conversas)`);
      const palavras = norm(cfg.conversa).split(' ').filter(w => w.length > 2);
      const parecidas = chats.filter(c => palavras.some(w => norm(c.name).includes(w))).slice(0, 10);
      if (parecidas.length) {
        console.log('   Conversas com nome parecido (copie o nome EXATO daqui):');
        parecidas.forEach(c => console.log(`     "${c.name}"`));
      } else {
        console.log('   Nenhuma com nome parecido. Primeiras conversas encontradas:');
        chats.slice(0, 10).forEach(c => console.log(`     "${c.name}"`));
      }
      continue;
    }
    const p = prepararPessoa(cfg, chat.id._serialized);
    p.chat = chat;
    console.log(`📥 Baixando fotos de hoje de "${cfg.conversa}"...`);
    await varrer(p, LIMITE_MENSAGENS);
    console.log(`   ${estadoDoDia(p, hojeStr()).registro.fotos.length} fotos de hoje de "${cfg.conversa}".`);
  }
  console.log('Pronto! Aguardando fotos novas de todos...');

  // A cada 20 segundos, confere as últimas mensagens e baixa as fotos novas
  let varrendo = false;
  let ultimaCompleta = Date.now();
  setInterval(async () => {
    if (varrendo) return;      // não começa outra varredura antes da anterior terminar
    varrendo = true;
    try {
      // de 10 em 10 minutos relê o DIA INTEIRO de cada conversa, pra garantir que nada ficou pra trás
      const completa = Date.now() - ultimaCompleta > REVARRER_DIA_MIN * 60000;
      if (completa) console.log('🔁 Conferindo de novo todas as fotos de hoje...');
      let antes = 0, depois = 0;
      for (const p of Object.values(pessoas)) {
        const e = estadoDoDia(p, hojeStr());
        antes += e.registro.fotos.length;
        await varrer(p, completa ? LIMITE_MENSAGENS : 100);
        depois += estadoDoDia(p, hojeStr()).registro.fotos.length;
      }
      if (completa) {
        ultimaCompleta = Date.now();
        console.log(depois > antes ? `🔁 Achei ${depois - antes} foto(s) que tinham ficado pra trás.` : '🔁 Tudo certo, nenhuma foto ficou pra trás.');
      }
    }
    finally { varrendo = false; }
  }, 20000);
});

// Olha as últimas mensagens da conversa e põe as fotos na fila, em ordem
async function varrer(p, limite) {
  let msgs;
  try { msgs = await p.chat.fetchMessages({ limit: limite }); }
  catch (e) { return console.log(`⚠️  [${p.cfg.pasta}] não consegui ler a conversa agora.`); }
  msgs.sort((a, b) => a.timestamp - b.timestamp); // ordem de envio
  for (const m of msgs) naFila(() => baixar(p, m));
  return fila;
}


client.initialize();
