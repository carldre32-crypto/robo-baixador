"""
PAINEL DE BAIXAS — abre no navegador (http://localhost:8765)
Mostra as fotos já separadas pelo Robô 2, por empresa (J&T e iMile),
com o código grande e o código de barras redesenhado na tela.
Dá pra marcar cada foto como "baixada" (fica salvo).
"""
import os
import re, json, datetime, threading, webbrowser, mimetypes, urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

PASTA = os.path.dirname(os.path.abspath(__file__))
PASTA_FOTOS = os.path.join(PASTA, "fotos")
PORTA = 8765
trava = threading.Lock()

EMPRESA = {
    "jt-reinaldo": ("jt", "Reinaldo"),
    "jt-marcelene": ("jt", "Marcelene"),
    "jt": ("jt", ""),
    "imile": ("imile", ""),
    "conferir": ("conferir", ""),
}


def ler_json(caminho):
    try:
        with open(caminho, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def dias_disponiveis():
    if not os.path.isdir(PASTA_FOTOS):
        return []
    return sorted((d for d in os.listdir(PASTA_FOTOS) if os.path.isdir(os.path.join(PASTA_FOTOS, d))), reverse=True)


def dados_do_dia(dia):
    itens = []
    pasta_dia = os.path.join(PASTA_FOTOS, dia)
    if not os.path.isdir(pasta_dia):
        return itens
    for pessoa in sorted(os.listdir(pasta_dia)):
        pp = os.path.join(pasta_dia, pessoa)
        if not os.path.isdir(pp):
            continue
        lidos = ler_json(os.path.join(pp, "leitor.json"))
        marcas = ler_json(os.path.join(pp, "painel.json"))
        entrada = os.path.join(pp, "entrada")
        fotos = sorted(f for f in os.listdir(entrada) if f.lower().endswith(".jpg")) if os.path.isdir(entrada) else []
        for arq in fotos:
            r = lidos.get(arq)
            m = marcas.get(arq, {})
            destino = m.get("destino") or (r["destino"] if r else "lendo")
            empresa, conta = EMPRESA.get(destino, ("lendo", ""))
            partes = arq.split("_")
            itens.append({
                "id": f"{pessoa}/{arq}",
                "pessoa": pessoa,
                "arquivo": arq,
                "numero": partes[0],
                "hora": partes[1].replace(".jpg", "") if len(partes) > 1 else "",
                "legenda": "_".join(partes[2:]).replace(".jpg", "").replace("-", " ") if len(partes) > 2 else "",
                "empresa": empresa,
                "conta": conta,
                "dia": dia,
                "codigo": m.get("codigo") or (r.get("codigo", "") if r else ""),
                "outros": [c for c in (r.get("codigos", []) if r else []) if isinstance(c, str)],
                "motivo": r.get("motivo", "") if r else "ainda não lida pelo Robô 2",
                "repetido": bool(r and "REPETIDO" in r.get("motivo", "")),
                "pelo_texto": bool(r and r.get("origem") == "texto" and not m.get("codigo")),
                "manual": bool(m.get("destino") or m.get("codigo")),
                "baixado": bool(m.get("baixado")),
                "foto": f"/foto/{urllib.parse.quote(dia)}/{urllib.parse.quote(pessoa)}/{urllib.parse.quote(arq)}",
            })
    return itens


def buscar(texto):
    """Procura uma foto pelo código (inteiro ou só um pedaço, ex.: os últimos números),
    pelo número da foto, pelo nome de quem mandou ou pela legenda — em TODOS os dias."""
    texto = texto.strip().lower()
    digitos = re.sub(r"\D", "", texto)
    so_numero = bool(digitos) and not re.sub(r"[\d\s.\-#]", "", texto)
    if (so_numero and len(digitos) < 3) or (not so_numero and len(texto) < 2):
        return []
    achados = []
    for dia in dias_disponiveis():
        for i in dados_do_dia(dia):
            nota = 0
            if so_numero:
                codigos = [i["codigo"]] + i["outros"]
                if digitos in codigos:
                    nota = 4
                elif any(c.endswith(digitos) for c in codigos if c):
                    nota = 3
                elif any(digitos in c for c in codigos if c):
                    nota = 2
                elif len(digitos) <= 4 and i["numero"].lstrip("0") == digitos.lstrip("0"):
                    nota = 1
            elif texto in (i["pessoa"] + " " + i["legenda"]).lower():
                nota = 1
            if nota:
                achados.append((nota, i))
            if len(achados) >= 400:
                break
    achados.sort(key=lambda a: -a[0])  # mesma nota: dia mais novo primeiro (ordem já vem assim)
    return [dict(i, nota=n) for n, i in achados[:60]]


def salvar_marca(dia, pessoa, arquivo, mudancas):
    pp = os.path.join(PASTA_FOTOS, dia, pessoa)
    if not os.path.isdir(pp) or os.sep in arquivo or "/" in arquivo:
        return False
    caminho = os.path.join(pp, "painel.json")
    with trava:
        marcas = ler_json(caminho)
        m = marcas.get(arquivo, {})
        for chave in ("baixado", "codigo", "destino"):
            if chave in mudancas:
                m[chave] = mudancas[chave]
        if "baixado" in mudancas:
            m["quando"] = datetime.datetime.now().strftime("%H:%M:%S") if mudancas["baixado"] else ""
        marcas[arquivo] = m
        with open(caminho, "w", encoding="utf-8") as f:
            json.dump(marcas, f, ensure_ascii=False, indent=2)
    return True


class Painel(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass  # não enche a tela

    def responder(self, codigo, corpo, tipo="application/json; charset=utf-8"):
        if isinstance(corpo, (dict, list)):
            corpo = json.dumps(corpo, ensure_ascii=False).encode("utf-8")
        elif isinstance(corpo, str):
            corpo = corpo.encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(url.query)
        if url.path in ("/", "/index.html"):
            with open(os.path.join(PASTA, "painel.html"), "rb") as f:
                return self.responder(200, f.read(), "text/html; charset=utf-8")
        if url.path == "/api/dias":
            return self.responder(200, {"hoje": datetime.date.today().isoformat(), "dias": dias_disponiveis()})
        if url.path == "/api/dados":
            dia = q.get("dia", [datetime.date.today().isoformat()])[0]
            return self.responder(200, dados_do_dia(dia))
        if url.path == "/api/buscar":
            return self.responder(200, buscar(q.get("q", [""])[0]))
        if url.path.startswith("/foto/"):
            partes = [urllib.parse.unquote(p) for p in url.path.split("/")[2:]]
            if len(partes) == 3 and not any(".." in p or "/" in p or "\\" in p for p in partes):
                caminho = os.path.join(PASTA_FOTOS, partes[0], partes[1], "entrada", partes[2])
                if os.path.isfile(caminho):
                    with open(caminho, "rb") as f:
                        return self.responder(200, f.read(), mimetypes.guess_type(caminho)[0] or "image/jpeg")
        self.responder(404, {"erro": "não encontrado"})

    def do_POST(self):
        if self.path != "/api/marcar":
            return self.responder(404, {"erro": "não encontrado"})
        try:
            tam = int(self.headers.get("Content-Length", 0))
            d = json.loads(self.rfile.read(tam) or b"{}")
            dia, pessoa, arquivo = d["dia"], d["pessoa"], d["arquivo"]
            if any(".." in x or "/" in x or "\\" in x for x in (dia, pessoa, arquivo)):
                raise ValueError("caminho inválido")
            ok = salvar_marca(dia, pessoa, arquivo, d.get("mudancas", {}))
            self.responder(200 if ok else 400, {"ok": ok})
        except Exception as e:
            self.responder(400, {"erro": str(e)})


if __name__ == "__main__":
    servidor = ThreadingHTTPServer(("127.0.0.1", PORTA), Painel)
    endereco = f"http://127.0.0.1:{PORTA}"
    print(f"🖥️  Painel ligado em {endereco}")
    print("   Deixe esta janela aberta. Para desligar, feche ela.")
    threading.Timer(1.5, lambda: webbrowser.open(endereco)).start()
    servidor.serve_forever()
