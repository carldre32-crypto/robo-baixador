"""
ROBÔ 2 — LEITOR E SEPARADOR DE FOTOS
Lê as fotos que o Robô 1 baixou e separa por EMPRESA (e conta, quando dá):
  jt-marcelene  -> J&T com anotação em VERMELHO
  jt-reinaldo   -> J&T com anotação só em AZUL
  jt            -> é J&T, mas não deu pra saber a conta (fica "sem nome")
  imile         -> iMile
  conferir      -> não deu pra saber nem a empresa
Também gera "resultado.csv" (abre no Excel) com o código de cada pacote.

Para ser rápido, lê em DUAS PASSADAS e usa vários núcleos do computador ao mesmo tempo:
  1ª passada: leitura rápida de todas as fotos novas (resolve a maioria em menos de 1 s
              e o painel já enche);
  2ª passada: as fotos difíceis (etiqueta torta, amassada, pequena) vão para segundo plano,
              com no máximo LIMITE_SEGUNDOS cada, sem segurar as fotos novas que chegam.
  3ª passada: o que sobrou sem pasta ou sem código já aparece no painel e, quando não há
              foto nova, o robô insiste uma por vez, com até LIMITE_INSISTIR segundos.

Uso:  python leitor.py              (fica ligado e separa cada foto nova sozinho)
      python leitor.py 2026-12-05   (processa outro dia uma vez)
"""
import sys, os, re, json, csv, shutil, datetime, time
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
import cv2
import numpy as np
import comparar

# Só a janela principal escreve os avisos (os ajudantes em paralelo ficam quietos)
_PRINCIPAL = __name__ == "__main__"

try:
    import zxingcpp  # leitor de código de barras
except ImportError:
    zxingcpp = None
    if _PRINCIPAL:
        print("⚠️  zxing-cpp não instalado: rode  pip install zxing-cpp  (a leitura fica bem pior sem ele)")

# Leitor de TEXTO (opcional). Se o Tesseract estiver instalado, o robô também
# lê as letras da etiqueta: acha "J&T", "iMile" e o número impresso embaixo das barras.
try:
    import pytesseract
    for _p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "tesseract", "tesseract.exe"),  # cópia dentro da pasta do robô
               r"C:\Program Files\Tesseract-OCR\tesseract.exe",
               r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
               os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Programs\Tesseract-OCR\tesseract.exe")):
        if os.path.exists(_p):
            pytesseract.pytesseract.tesseract_cmd = _p
            break
    pytesseract.get_tesseract_version()
    TEM_OCR = True
except Exception:
    TEM_OCR = False
    if _PRINCIPAL:
        print("ℹ️  Leitura de texto desligada (Tesseract não instalado). O robô usa só o código de barras.")

PASTA_FOTOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fotos")
VERSAO = 15  # fotos que caíram em "conferir" numa versão antiga são lidas de novo

# ====== AJUSTES ======
LIMITE_VERMELHO = 0.30  # % da etiqueta com tinta vermelha pra contar como "vermelho"
LIMITE_AZUL = 0.30      # % da etiqueta com tinta azul pra contar como "azul"
LIMITE_SEGUNDOS = 8     # foto difícil: desiste depois disso e deixa o código para digitar à mão
LIMITE_LETRAS = 18      # menos letras em fileira que isso (e sem código nem etiqueta) = fachada
LIMITE_INSISTIR = 90    # 3ª passada: tempo que insiste em cada foto que sobrou (0 = desliga)
NUCLEOS = 4             # quantas fotos difíceis lê ao mesmo tempo (0 = decide sozinho)
INTERVALO = 5           # de quantos em quantos segundos olha se chegou foto nova
# =====================

# Padrões de código
RE_JT = re.compile(r"^(888\d{12}|9998\d{11})$")     # J&T: 888... ou 9998... (15 dígitos)
RE_IMILE = re.compile(r"^(332\d{10}|611\d{10})$")   # iMile: 332... ou 611... (13 dígitos)
RE_CNBR = re.compile(r"^CNBR\d{11}$")               # J&T: etiquetas AliExpress/Cainiao


# Segundo leitor de barras (opcional): pyzbar. Às vezes lê o que o zxing não lê.
try:
    from pyzbar import pyzbar
except Exception:
    pyzbar = None

_erros_avisados = set()

# Só códigos de barras em linha (os das etiquetas). Não tenta QR e outros quadrados:
# fica mais rápido e some o aviso "Invalid number of error correction symbols".
_FORMATOS_ZXING = {}
if zxingcpp and hasattr(zxingcpp.BarcodeFormat, "LinearCodes"):
    _FORMATOS_ZXING = {"formats": zxingcpp.BarcodeFormat.LinearCodes}


def _avisar_erro(nome, e):
    if nome not in _erros_avisados:
        _erros_avisados.add(nome)
        print(f"⚠️  erro no leitor {nome}: {type(e).__name__}: {e}")


# ---------------------------------------------------------------- código de barras
def _decodificar(v):
    achados = set()
    if v.ndim == 3:
        v = cv2.cvtColor(v, cv2.COLOR_BGR2GRAY)
    v = np.ascontiguousarray(v, dtype=np.uint8)
    if zxingcpp:
        try:
            for r in zxingcpp.read_barcodes(v, **_FORMATOS_ZXING):
                if r.text:
                    achados.add(r.text.strip())
        except Exception as e:
            _avisar_erro("zxing", e)
    if pyzbar and not _uteis(achados):
        try:
            # só Code128 (o das etiquetas); evita os avisos "pdf417.c Assertion" do zbar
            for r in pyzbar.decode(v, symbols=[pyzbar.ZBarSymbol.CODE128]):
                achados.add(r.data.decode("utf-8", "ignore").strip())
        except Exception as e:
            _avisar_erro("pyzbar", e)
    if not zxingcpp and not pyzbar:
        try:
            ok, textos, _, _ = cv2.barcode.BarcodeDetector().detectAndDecodeWithType(v)
            if ok:
                achados.update(t.strip() for t in textos if t)
        except Exception:
            pass
    return achados


def _code128_teste(texto="888002898990379"):
    """Desenha um código de barras de teste (Code128-B) pra conferir se o leitor funciona."""
    P = ["212222","222122","222221","121223","121322","131222","122213","122312","132212","221213","221312","231212","112232","122132","122231","113222","123122","123221","223211","221132","221231","213212","223112","312131","311222","321122","321221","312212","322112","322211","212123","212321","232121","111323","131123","131321","112313","132113","132311","211313","231113","231311","112133","112331","132131","113123","113321","133121","313121","211331","231131","213113","213311","213131","311123","311321","331121","312113","312311","332111","314111","221411","431111","111224","111422","121124","121421","141122","141221","112214","112412","122114","122411","142112","142211","241211","221114","413111","241112","134111","111242","121142","121241","114212","124112","124211","411212","421112","421211","212141","214121","412121","111143","111341","131141","114113","114311","411113","411311","113141","114131","311141","411131","211412","211214","211232","2331112"]
    vals = [104] + [ord(c) - 32 for c in texto]
    vals.append((vals[0] + sum(v * (i + 1) for i, v in enumerate(vals[1:]))) % 103)
    vals.append(106)
    modulos = "".join(P[v] for v in vals)
    larg = 3
    linha = []
    preto = True
    for m in modulos:
        linha += [0 if preto else 255] * int(m) * larg
        preto = not preto
    linha = [255] * 40 + linha + [255] * 40
    return np.tile(np.array(linha, np.uint8), (120, 1))


def testar_leitor():
    leitores = [n for n, m in (("zxing", zxingcpp), ("pyzbar", pyzbar)) if m]
    lidos = _decodificar(_code128_teste())
    if "888002898990379" in lidos:
        print(f"✅ Leitor de código de barras funcionando ({' + '.join(leitores)})")
    else:
        print(f"❌ O leitor de código de barras NÃO está funcionando ({' + '.join(leitores) or 'nenhum'}).")
        print("   Rode o INSTALAR.bat de novo. Se continuar, mande um print desta janela.")


def _uteis(codigos):
    nums = {c if RE_CNBR.match(c) else re.sub(r"\D", "", c) for c in codigos}
    return {c for c in nums if RE_JT.match(c) or RE_IMILE.match(c) or RE_CNBR.match(c)}


def _nitidez(g):
    borrada = cv2.GaussianBlur(g, (0, 0), 3)
    return cv2.addWeighted(g, 1.8, borrada, -0.8, 0)


def _redimensionar(g, lado_alvo):
    esc = lado_alvo / max(g.shape[:2])
    if abs(esc - 1) < 0.05:
        return g
    return cv2.resize(g, None, fx=esc, fy=esc, interpolation=cv2.INTER_CUBIC if esc > 1 else cv2.INTER_AREA)


def _girar(g, graus):
    h, w = g.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), graus, 1.0)
    cos, sen = abs(M[0, 0]), abs(M[0, 1])
    nw, nh = int(h * sen + w * cos), int(h * cos + w * sen)
    M[0, 2] += nw / 2 - w / 2
    M[1, 2] += nh / 2 - h / 2
    return cv2.warpAffine(g, M, (nw, nh), borderValue=255)


class Prazo:
    """Relógio da foto: diz se ainda dá tempo de tentar mais um jeito de ler."""

    def __init__(self, segundos=None):
        self.fim = time.monotonic() + segundos if segundos else None
        self.estourou = False

    def restante(self):
        return None if self.fim is None else self.fim - time.monotonic()

    def acabou(self):
        if self.fim is not None and time.monotonic() >= self.fim:
            self.estourou = True
        return self.estourou

    def antes(self, segundos):
        """Um prazo menor dentro deste (para guardar tempo para a leitura de texto)."""
        p = Prazo()
        if self.fim is not None:
            p.fim = min(self.fim, time.monotonic() + segundos)
        return p


def ler_codigos(img, modo="completo", prazo=None, codigos=None):
    """Lê os códigos da foto. Começa rápido e vai apertando até achar um código útil.
    modo "rapido": só os jeitos rápidos (1ª passada);
    modo "dificil": só os jeitos demorados, até o prazo acabar (2ª passada);
    modo "completo": tudo, um depois do outro."""
    codigos = set(codigos or ())
    prazo = prazo or Prazo()
    cinza = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8)).apply(cinza)

    class Pronto(Exception):
        pass

    def tentar(v):
        if modo != "rapido" and prazo.acabou():
            raise Pronto  # passou do tempo: desiste
        codigos.update(_decodificar(v))
        if _uteis(codigos):
            raise Pronto

    try:
        if modo in ("rapido", "completo"):
            # 1) rápido: foto inteira
            for v in (img, clahe):
                tentar(v)
            # 2) foto inteira em vários tamanhos e com mais nitidez
            for lado in (1200, 2000, 2800):
                base = _redimensionar(clahe, lado)
                for v in (base, _nitidez(base)):
                    tentar(v)
        if modo == "rapido":
            return codigos

        # 3) só a etiqueta, maior, nítida, preto-e-branco, girada
        m = mascara_etiqueta(img).astype(np.uint8)
        x, y, w, h = cv2.boundingRect(m)
        recorte = clahe[y:y + h, x:x + w] if (w > 80 and h > 80) else clahe
        for lado in (1600, 2400, 3200):
            base = _redimensionar(recorte, lado)
            nitida = _nitidez(base)
            _, pb = cv2.threshold(nitida, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            adapt = cv2.adaptiveThreshold(nitida, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 41, 10)
            for v in (base, nitida, pb, adapt):
                tentar(v)
            # etiqueta torta: gira um pouquinho pros dois lados
            for graus in (-12, -6, 6, 12):
                tentar(_girar(nitida, graus))

        # 4) etiqueta amassada: corta em pedaços e lê cada um ampliado
        alvo = _nitidez(_redimensionar(recorte, 2400))
        H, W = alvo.shape[:2]
        for linhas, colunas in ((2, 1), (1, 2), (3, 1), (2, 2)):
            ph, pw = H // linhas, W // colunas
            for i in range(linhas):
                for j in range(colunas):
                    y0, x0 = max(0, i * ph - ph // 4), max(0, j * pw - pw // 4)
                    pedaco = alvo[y0:min(H, (i + 1) * ph + ph // 4), x0:min(W, (j + 1) * pw + pw // 4)]
                    tentar(_redimensionar(pedaco, 1800))

        # 5) etiqueta torta em qualquer ângulo: amplia 2x e vai girando de 10 em 10 graus
        recorte_cinza = cinza[y:y + h, x:x + w] if (w > 80 and h > 80) else cinza
        for escala, passo in ((2, 10), (3, 15)):
            ampliada = cv2.resize(recorte_cinza, None, fx=escala, fy=escala, interpolation=cv2.INTER_CUBIC)
            for graus in range(0, 180, passo):
                v = _girar(ampliada, graus)
                tentar(v)
                tentar(cv2.GaussianBlur(v, (3, 3), 0))
    except Pronto:
        pass
    return codigos


# ---------------------------------------------------------------- texto (OCR)
TROCAS = str.maketrans({"O": "0", "o": "0", "D": "0", "I": "1", "l": "1", "|": "1", "S": "5", "B": "8", "Z": "2"})


def _ocr(v, cfg, prazo):
    """Uma leitura do Tesseract, respeitando o tempo que sobra."""
    if prazo.acabou():
        return None
    resto = prazo.restante()
    try:
        return pytesseract.image_to_string(v, config=cfg, timeout=max(1, resto) if resto is not None else 0)
    except Exception:
        return ""


def ler_texto(img, prazo=None, reforco=False):
    """Lê as letras da etiqueta (só se o Tesseract estiver instalado)."""
    if not TEM_OCR:
        return ""
    prazo = prazo or Prazo()
    m = mascara_etiqueta(img).astype(np.uint8)
    x, y, w, h = cv2.boundingRect(m)
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if w > 80 and h > 80:
        g = g[y:y + h, x:x + w]
    g = _redimensionar(g, 2200)
    texto = ""
    for giro in (None, cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE, cv2.ROTATE_180):
        v = g if giro is None else cv2.rotate(g, giro)
        lido = _ocr(v, "--psm 11", prazo)
        if lido is None:
            return texto  # passou do tempo
        texto += "\n" + lido
        if empresa_pelo_texto(texto) and codigos_pelo_texto(texto):
            return texto
    # 2ª tentativa: foto inteira ampliada, lendo linha por linha (pega o número
    # impresso embaixo/acima das barras quando a etiqueta é pequena na foto)
    g2 = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    g2 = _redimensionar(g2, max(2400, max(g2.shape[:2]) * 2) if max(g2.shape[:2]) < 1600 else max(g2.shape[:2]))
    for giro in (None, cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE, cv2.ROTATE_180):
        v = g2 if giro is None else cv2.rotate(g2, giro)
        for cfg in ("--psm 6", "--psm 6 -c tessedit_char_whitelist=0123456789"):
            lido = _ocr(v, cfg, prazo)
            if lido is None:
                return texto  # passou do tempo
            texto += "\n" + lido
            if codigos_pelo_texto(texto):
                return texto
    if not reforco:
        return texto
    # reforço (3ª passada): etiqueta inclinada
    for graus in (-20, -10, 10, 20):
        lido = _ocr(_girar(g, graus), "--psm 11", prazo)
        if lido is None:
            return texto
        texto += "\n" + lido
        if empresa_pelo_texto(texto) and codigos_pelo_texto(texto):
            return texto
    # foto escura, sombra ou letra fraca, com contraste melhorado
    claro = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(g)
    _, pb = cv2.threshold(claro, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    adapt = cv2.adaptiveThreshold(claro, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 41, 12)
    for base in (claro, pb, adapt):
        for giro in (None, cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_90_COUNTERCLOCKWISE, cv2.ROTATE_180):
            v = base if giro is None else cv2.rotate(base, giro)
            lido = _ocr(v, "--psm 11", prazo)
            if lido is None:
                return texto
            texto += "\n" + lido
            if empresa_pelo_texto(texto) and codigos_pelo_texto(texto):
                return texto
    return texto


def empresa_pelo_texto(texto):
    t = texto.lower()
    # Tudo que não é iMile é J&T (Shein, Temu, TikTok, Mercado Livre, Gocase...).
    # "711-00" é a rota impressa em toda etiqueta J&T ("PA 711-00 004").
    # outras rotas J&T ("PA 014-00"); a "PAA-103" é da iMile e não entra aqui
    jt = len(re.findall(r"\bpa[\s,.]{1,3}\d{3}\s*-\s*\d\d|j\s*[&8]\s*t|express|jetsl|jtsl|jethub|shein|temu|tiktok|gocase|711\s*[-,.]?\s*0\s*0", t))
    im = len(re.findall(r"i\s*mile|imile\.com|paai|pa4|paa\s*-?\s*103", t))
    if jt > im:
        return "jt"
    if im > jt:
        return "imile"
    return ""


def codigos_pelo_texto(texto):
    achados = set()
    for linha in texto.splitlines():
        s = re.sub(r"[\s.\-]", "", linha).translate(TROCAS)
        for c in re.findall(r"\d{13,15}", s):
            if RE_JT.match(c) or RE_IMILE.match(c):
                achados.add(c)
        for c in re.findall(r"CNBR([0-9OIL]{11})", re.sub(r"[\s.\-]", "", linha).upper()):
            achados.add("CNBR" + c.translate(str.maketrans("OIL", "011")))
    return sorted(achados)


# ---------------------------------------------------------------- cor da caneta
def mascara_etiqueta(img):
    """Acha a área branca da etiqueta (pra ignorar mão, chão, saco)."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    branco = ((hsv[..., 1] < 60) & (hsv[..., 2] > 150)).astype(np.uint8) * 255
    branco = cv2.morphologyEx(branco, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    contornos, _ = cv2.findContours(branco, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contornos:
        return np.ones(img.shape[:2], bool)
    maior = max(contornos, key=cv2.contourArea)
    m = np.zeros(branco.shape, np.uint8)
    cv2.drawContours(m, [maior], -1, 255, -1)
    m = cv2.erode(m, np.ones((15, 15), np.uint8))
    return m > 0


def cores_da_caneta(img):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    m = mascara_etiqueta(img)
    area = max(m.sum(), 1)
    # caneta é tinta em cima de PAPEL BRANCO: assim o saco azul-escuro, a mão e o chão não contam
    lado = max(15, max(img.shape[:2]) // 40) | 1
    papel = cv2.boxFilter(((s < 70) & (v > 130)).astype(np.float32), -1, (lado, lado)) > 0.35
    m = m & papel
    vermelho = (((h < 10) | (h > 165)) & (s > 110) & (v > 100) & m).sum() / area * 100
    azul = ((h > 100) & (h < 140) & (s > 70) & (v > 40) & m).sum() / area * 100
    return vermelho, azul


def conta_pela_cor(vermelho, azul):
    """Qual caneta manda: "vermelho", "azul", "os dois" (empate, confira) ou "" (nenhuma).
    Antes qualquer pontinho vermelho (fita, logo, dedo) ganhava do azul; agora a cor
    precisa ser pelo menos o DOBRO da outra para decidir sozinha."""
    tem_v, tem_a = vermelho >= LIMITE_VERMELHO, azul >= LIMITE_AZUL
    if tem_v and (not tem_a or vermelho >= 2 * azul):
        return "vermelho"
    if tem_a and (not tem_v or azul >= 2 * vermelho):
        return "azul"
    return "os dois" if tem_v and tem_a else ""


# ---------------------------------------------------------------- decisão
def tem_codigo_de_barras(img):
    """Acha barras de etiqueta na foto, mesmo pequenas demais para ler o número
    (foto da carga inteira, com várias etiquetas pequenas). Se achar, não é fachada."""
    try:
        g = _redimensionar(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), 2000)
        def tem_preto(v, quadro):
            # código de barras de verdade tem barra escura; azulejo e grade clara não contam
            m = np.zeros(v.shape, np.uint8)
            cv2.fillConvexPoly(m, quadro.astype(np.int32), 1)
            return bool(m.any()) and (v[m > 0] < 100).mean() > 0.05

        detector = cv2.barcode.BarcodeDetector()
        # foto inteira e depois em 4 pedaços ampliados (etiquetas pequenas no meio da carga)
        h, w = g.shape[:2]
        pedacos = [g] + [_redimensionar(g[y:y + h * 6 // 10, x:x + w * 6 // 10], 2000)
                         for y in (0, h * 4 // 10) for x in (0, w * 4 // 10)]
        for v in pedacos:
            ok, pontos = detector.detect(v)
            if ok and pontos is not None and any(tem_preto(v, q) for q in pontos):
                return True
        return False
    except Exception:
        return False


def tem_retangulo_de_etiqueta(img):
    """Etiqueta = retângulo branco bem 'cheio': um grande (etiqueta borrada que o OCR não leu)
    ou vários pequenos (foto da carga inteira, cheia de etiquetas)."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    branco = ((hsv[..., 1] < 60) & (hsv[..., 2] > 150)).astype(np.uint8) * 255
    branco = cv2.morphologyEx(branco, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    cs, _ = cv2.findContours(branco, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    total = img.shape[0] * img.shape[1]
    pequenos = 0
    for c in cs:
        area = cv2.contourArea(c)
        if area < 0.003 * total or area > 0.8 * total:
            continue  # pontinho, ou branco na foto quase toda (parede/azulejo, não etiqueta)
        (_, _), (w, h), _ = cv2.minAreaRect(c)
        if w * h > 0 and area / (w * h) > 0.8 and 0.3 < min(w, h) / max(w, h):
            if area >= 0.05 * total:
                return True
            pequenos += 1
    return pequenos >= 3


def parece_etiqueta(texto):
    t = (texto or "").lower()
    return bool(re.search(r"destinat|remet|receiver|sender|\bcep\b|order|\d{9,}|711|\bpa[\s,.]{1,3}\d{3}\s*-", t))


def tem_texto_impresso(img):
    """Etiqueta tem muitas letras pequenas em fileira sobre papel branco; fachada quase não tem.
    Não usa o OCR: leva uma fração de segundo e não depende do tempo que sobrou."""
    peq = _redimensionar(img, 1600)
    hsv = cv2.cvtColor(peq, cv2.COLOR_BGR2HSV)
    papel = cv2.boxFilter(((hsv[..., 1] < 70) & (hsv[..., 2] > 130)).astype(np.float32), -1, (31, 31)) > 0.55
    tinta = cv2.adaptiveThreshold(cv2.cvtColor(peq, cv2.COLOR_BGR2GRAY), 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                  cv2.THRESH_BINARY_INV, 31, 12)
    tinta[~papel] = 0
    _, _, caixas, centros = cv2.connectedComponentsWithStats(tinta)
    letras = [(cx, cy, h) for (_, _, w, h, a), (cx, cy) in zip(caixas[1:], centros[1:])
              if 5 <= h <= 28 and 2 <= w <= 30 and a >= 8]
    if not letras:
        return False
    p = np.array(letras)
    em_fileira = 0
    for x, y, h in p:
        vizinhas = ((np.abs(p[:, 1] - y) < h * 0.35) & (np.abs(p[:, 0] - x) < h * 4)
                    & (np.abs(p[:, 2] - h) < h * 0.3))
        em_fileira += vizinhas.sum() >= 5
    return bool(em_fileira >= LIMITE_LETRAS)


def classificar(arquivo, modo="completo", limite=None, ja_lidos=(), reforco=False):
    """Decide para onde vai a foto.
    modo "rapido": se não achar um código útil logo, devolve {"pendente": True, ...} para a 2ª passada;
    modo "dificil": tenta os jeitos demorados (e as letras) por no máximo `limite` segundos."""
    img = cv2.imread(arquivo)
    if img is None:
        return dict(destino="conferir", motivo="foto não abriu", codigo="", codigos="", origem="", vermelho=0, azul=0)

    prazo = Prazo(limite if modo == "dificil" else None)
    # guarda uns 40% do tempo para a leitura das letras, se o Tesseract estiver instalado
    prazo_barras = prazo.antes(limite * 0.6) if (modo == "dificil" and limite and TEM_OCR) else prazo
    codigos = ler_codigos(img, modo, prazo_barras, ja_lidos)
    if modo == "rapido" and not _uteis(codigos):
        # fachada e carga já saem aqui, sem gastar tempo procurando código
        try:
            tipo = comparar.parecida_com(img)
        except Exception:
            tipo = ""
        if tipo in ("fachada", "carga"):
            return dict(destino=tipo, motivo=f"parecida com os exemplos de {tipo}", codigo="", origem="",
                        codigos=" | ".join(sorted(codigos)), vermelho=0, azul=0)
        return {"pendente": True, "codigos": sorted(codigos)}
    uteis = _uteis(codigos)
    # compara com as fotos de exemplo (fachada / carga / encomenda)
    try:
        parecida = comparar.parecida_com(img)
    except Exception as e:
        _avisar_erro("comparação com exemplos", e)
        parecida = ""
    # carga: várias etiquetas na mesma foto, então um código só não vale por ela
    if parecida == "carga" and len(uteis) != 1:
        return dict(destino="carga", motivo="parecida com os exemplos de carga", codigo="", origem="",
                    codigos=" | ".join(sorted(codigos)), vermelho=0, azul=0)
    if parecida == "fachada" and not uteis:
        return dict(destino="fachada", motivo="parecida com os exemplos de fachada", codigo="", origem="",
                    codigos=" | ".join(sorted(codigos)), vermelho=0, azul=0)
    # o número 888/9998 vale mais; o CNBR só quando não há o outro
    jt = sorted(c for c in uteis if RE_CNBR.match(c)) + sorted(c for c in uteis if RE_JT.match(c))
    imile = sorted(c for c in uteis if RE_IMILE.match(c))
    vermelho, azul = cores_da_caneta(img)
    base = dict(codigos=" | ".join(sorted(codigos)), vermelho=round(vermelho, 2), azul=round(azul, 2))

    empresa, codigo, origem = "", "", ""
    texto = ""
    if jt:
        empresa, codigo, origem = "jt", jt[-1], "barras"
    elif imile:
        empresa, codigo, origem = "imile", imile[0], "barras"
    else:
        # barras não leram: tenta pelas letras da etiqueta
        texto = ler_texto(img, prazo, reforco)
        if texto:
            pelo_texto = codigos_pelo_texto(texto)
            jt_t = [c for c in pelo_texto if RE_JT.match(c)] or [c for c in pelo_texto if RE_CNBR.match(c)]
            im_t = [c for c in pelo_texto if RE_IMILE.match(c)]
            empresa = empresa_pelo_texto(texto) or ("jt" if jt_t else "imile" if im_t else "")
            candidatos = jt_t if empresa == "jt" else im_t if empresa == "imile" else []
            if len(candidatos) == 1:
                codigo, origem = candidatos[0], "texto"

    aviso = " — código lido pelas letras, confira" if origem == "texto" else ""
    if not codigo and empresa:
        aviso = " — código não lido, digite à mão"
    if not codigo and (prazo.estourou or prazo_barras.estourou):
        aviso += f" (desistiu depois de {limite:g} s)"

    if empresa == "imile":
        return dict(base, destino="imile", motivo="iMile" + aviso, codigo=codigo, origem=origem)
    if empresa == "jt":
        conta = conta_pela_cor(vermelho, azul)
        if conta == "vermelho":
            return dict(base, destino="jt-marcelene", motivo="J&T + vermelho" + aviso, codigo=codigo, origem=origem)
        if conta == "azul":
            return dict(base, destino="jt-reinaldo", motivo="J&T + azul" + aviso, codigo=codigo, origem=origem)
        duvida = " (tem vermelho e azul, confira a caneta)" if conta == "os dois" else ""
        return dict(base, destino="jt", motivo="J&T, conta não identificada" + duvida + aviso, codigo=codigo, origem=origem)

    # sem código, sem barras, sem retângulo de etiqueta e sem texto impresso: fachada/local.
    # Vale mesmo que o tempo tenha acabado (numa fachada o robô gasta o tempo todo procurando texto)
    # se os exemplos dizem que é encomenda, nunca vai para fachada
    if (parecida != "encomenda" and not codigos and not re.search(r"destinat|remet|receiver|sender|pedido|devolu", texto.lower())
            and not tem_retangulo_de_etiqueta(img) and not tem_codigo_de_barras(img) and not tem_texto_impresso(img)):
        return dict(base, destino="fachada", motivo="sem etiqueta — provável foto da fachada/local",
                    codigo="", origem="")
    # Caneta só azul = J&T Reinaldo (nas etiquetas da iMile a anotação é sempre vermelha)
    # (só se o texto da foto parece mesmo de etiqueta; senão uma parede/céu azul viraria "J&T")
    if conta_pela_cor(vermelho, azul) == "azul" and parece_etiqueta(texto):
        return dict(base, destino="jt-reinaldo", motivo="J&T pela caneta azul — código não lido, digite à mão",
                    codigo="", origem="")
    if vermelho >= LIMITE_VERMELHO:
        dica = "tem vermelho: iMile ou J&T Marcelene"
    else:
        dica = "sem cor clara"
    return dict(base, destino="conferir", motivo=f"empresa não identificada ({dica})" + aviso, codigo="", origem="")


# ---------------------------------------------------------------- trabalho em paralelo
def _preparar_ajudante():
    """Cada ajudante usa 1 núcleo só (senão vários brigam pelo mesmo processador)."""
    os.environ["OMP_THREAD_LIMIT"] = "1"  # o Tesseract também
    try:
        cv2.setNumThreads(1)
    except Exception:
        pass


def _ler_rapido(arquivo):
    try:
        return classificar(arquivo, "rapido")
    except Exception:
        return {"pendente": True, "codigos": []}  # deixa para a 2ª passada


def _ler_dificil(arquivo, ja_lidos):
    return classificar(arquivo, "dificil", LIMITE_SEGUNDOS, ja_lidos)


def _insistir(arquivo, ja_lidos):
    return classificar(arquivo, "dificil", LIMITE_INSISTIR, ja_lidos, reforco=True)


def _nota(r):
    """Quanto a foto já foi resolvida: código vale mais que só a pasta."""
    pasta = {"jt-marcelene": 2, "jt-reinaldo": 2, "imile": 2, "jt": 1}.get(r.get("destino"), 0)
    return pasta + (4 if r.get("codigo") else 0)


def _falta_insistir(r):
    if r["destino"] == "carga" or r.get("motivo", "").startswith("parecida com"):
        return False
    return not r.get("insistiu") and (r["destino"] in ("conferir", "fachada", "jt") or not r.get("codigo"))


def _quantos_nucleos():
    total = os.cpu_count() or 2
    if NUCLEOS:
        return max(1, min(NUCLEOS, total))
    return max(1, min(4, total - 1))


# ---------------------------------------------------------------- pastas
def _ler_json(caminho):
    try:
        with open(caminho, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


class Leitor:
    """Lê as fotos em duas passadas: rápida para todas, demorada só para as difíceis
    (em segundo plano, sem segurar as fotos novas)."""

    def __init__(self):
        self.nucleos = _quantos_nucleos()
        self.pessoas = []
        self._abrir()

    def _abrir(self):
        self.rapido = ProcessPoolExecutor(self.nucleos, initializer=_preparar_ajudante)
        self.dificil = ProcessPoolExecutor(self.nucleos, initializer=_preparar_ajudante)
        self.na_fila = {}  # (pasta_pessoa, nome) -> leitura demorada em andamento
        self.fundo = ProcessPoolExecutor(1, initializer=_preparar_ajudante)  # 3ª passada: 1 núcleo só
        self.insistindo = None  # (pasta_pessoa, nome, leitura em andamento)

    def _reabrir(self):
        print("⚠️  um ajudante parou de repente; reiniciando a leitura das fotos difíceis")
        for pool in (self.rapido, self.dificil, self.fundo):
            pool.shutdown(wait=False, cancel_futures=True)
        self._abrir()

    def fechar(self):
        for pool in (self.rapido, self.dificil, self.fundo):
            pool.shutdown(wait=False, cancel_futures=True)

    # ---------- uma pasta de pessoa
    def _novas(self, pasta_pessoa, feitos):
        entrada = os.path.join(pasta_pessoa, "entrada")
        if not os.path.isdir(entrada):
            return []
        agora = time.time()

        def precisa_ler(f):
            if (pasta_pessoa, f) in self.na_fila:
                return False  # já está sendo lida em segundo plano
            if agora - os.path.getmtime(os.path.join(entrada, f)) <= 3:
                return False  # o Robô 1 pode estar terminando de salvar
            r = feitos.get(f)
            if r is None:
                return True
            # a cópia separada foi apagada (pela pessoa ou pelo botão "Ler de novo" do painel): lê de novo
            if not os.path.exists(os.path.join(pasta_pessoa, r["destino"], r.get("salvo_como", f))):
                return True
            # tenta de novo o que não foi bem lido (ou pode ter ido para a pasta errada) numa versão antiga do robô
            # (o que a pessoa corrigiu à mão no painel fica no painel.json e continua valendo)
            return r.get("versao", 1) < VERSAO and (
                r["destino"] in ("conferir", "fachada", "jt-marcelene", "jt-reinaldo") or not r.get("codigo"))

        return [f for f in sorted(os.listdir(entrada)) if f.lower().endswith(".jpg") and precisa_ler(f)]

    def _guardar(self, pasta_pessoa, nome, r):
        """Copia a foto para a pasta certa e anota no leitor.json e no resultado.csv."""
        arq_feitos = os.path.join(pasta_pessoa, "leitor.json")
        feitos = _ler_json(arq_feitos)
        antigo = feitos.get(nome)
        if antigo:  # apaga a cópia antiga antes de guardar a nova
            try:
                os.remove(os.path.join(pasta_pessoa, antigo["destino"], antigo.get("salvo_como", nome)))
            except OSError:
                pass
        if r["codigo"]:
            igual = next((n for n, x in sorted(feitos.items()) if n != nome and x.get("codigo") == r["codigo"]), None)
            if igual:
                r["motivo"] += f" | REPETIDO (mesmo pacote da {igual})"

        destino = os.path.join(pasta_pessoa, r["destino"])
        os.makedirs(destino, exist_ok=True)
        num = nome.split("_")[0]
        novo_nome = f"{num}_{r['codigo']}.jpg" if r["codigo"] else nome
        shutil.copy2(os.path.join(pasta_pessoa, "entrada", nome), os.path.join(destino, novo_nome))
        feitos[nome] = dict(r, arquivo=nome, salvo_como=novo_nome, versao=VERSAO)
        icone = "✅" if r["destino"] != "conferir" and r["codigo"] else "🟡" if r["destino"] != "conferir" else "❓"
        print(f"  {icone} {nome} -> {r['destino']:13} {r['codigo']:16} ({r['motivo']})")
        self._salvar(pasta_pessoa, feitos)

    def _salvar(self, pasta_pessoa, feitos):
        arq_feitos = os.path.join(pasta_pessoa, "leitor.json")
        temp = arq_feitos + ".tmp"
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(feitos, f, ensure_ascii=False, indent=2)
        os.replace(temp, arq_feitos)  # o painel nunca pega o arquivo pela metade
        self._csv(pasta_pessoa, feitos)

    @staticmethod
    def _csv(pasta_pessoa, feitos):
        with open(os.path.join(pasta_pessoa, "resultado.csv"), "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["foto", "destino", "codigo", "origem_do_codigo", "motivo", "vermelho_%", "azul_%", "todos_os_codigos_lidos"])
            for nome in sorted(feitos):
                r = feitos[nome]
                w.writerow([nome, r["destino"], r["codigo"], r.get("origem", ""), r["motivo"], r["vermelho"], r["azul"], r["codigos"]])

    # ---------- 3ª passada: insiste no que sobrou, sem atrapalhar as fotos novas
    def insistir(self):
        if not LIMITE_INSISTIR:
            return
        if self.insistindo:
            pp, nome, fut = self.insistindo
            if not fut.done():
                return
            self.insistindo = None
            try:
                self._aplicar_insistencia(pp, nome, fut.result())
            except BrokenProcessPool:
                self._reabrir()
                return
            except Exception as e:
                print(f"⚠️  não consegui insistir em {nome}: {e}")
                self._aplicar_insistencia(pp, nome, None)
        if self.na_fila:
            return  # primeiro as fotos que ainda não apareceram no painel
        fila = []
        for pp in self.pessoas:
            marcas = _ler_json(os.path.join(pp, "painel.json"))
            for nome, r in _ler_json(os.path.join(pp, "leitor.json")).items():
                m = marcas.get(nome, {})
                if m.get("baixado") or m.get("destino") or m.get("codigo"):
                    continue  # você já resolveu essa à mão
                if _falta_insistir(r) and os.path.exists(os.path.join(pp, "entrada", nome)):
                    # primeiro as de "conferir", as fachadas por último; entre iguais, a mais nova
                    ordem = {"conferir": 2, "fachada": 0}.get(r["destino"], 1)
                    fila.append((ordem, nome, pp, r))
        if fila:
            _, nome, pp, r = max(fila, key=lambda x: x[:2])
            lidos = [c.strip() for c in str(r.get("codigos", "")).split("|") if c.strip()]
            caminho = os.path.join(pp, "entrada", nome)
            self.insistindo = (pp, nome, self.fundo.submit(_insistir, caminho, lidos))

    def _aplicar_insistencia(self, pasta_pessoa, nome, novo):
        """Só troca de pasta se o resultado novo for melhor que o antigo."""
        arq_feitos = os.path.join(pasta_pessoa, "leitor.json")
        feitos = _ler_json(arq_feitos)
        antigo = feitos.get(nome)
        if not antigo or not os.path.exists(os.path.join(pasta_pessoa, antigo["destino"], antigo.get("salvo_como", nome))):
            return  # pediram para ler de novo nesse meio tempo
        m = _ler_json(os.path.join(pasta_pessoa, "painel.json")).get(nome, {})
        if m.get("baixado") or m.get("destino") or m.get("codigo"):
            return
        if novo and (_nota(novo) > _nota(antigo) or
                     (_nota(novo) == _nota(antigo) and {novo["destino"], antigo["destino"]} == {"conferir", "fachada"})):
            self._guardar(pasta_pessoa, nome, dict(novo, insistiu=True))
        else:
            antigo["insistiu"] = True
            self._salvar(pasta_pessoa, feitos)

    # ---------- uma volta
    def passada_rapida(self, pastas_pessoas):
        """1ª passada: todas as fotos novas de todo mundo, vários núcleos ao mesmo tempo."""
        tarefas = []
        for pp in pastas_pessoas:
            feitos = _ler_json(os.path.join(pp, "leitor.json"))
            tarefas += [(pp, n) for n in self._novas(pp, feitos)]
        if not tarefas:
            return
        print(f"\n📷 {len(tarefas)} fotos novas para ler")
        caminhos = [os.path.join(pp, "entrada", n) for pp, n in tarefas]
        dificeis = []
        try:
            # cada foto aparece assim que é lida (não espera as outras)
            resultados = self.rapido.map(_ler_rapido, caminhos, chunksize=1)
            for (pp, nome), caminho, r in zip(tarefas, caminhos, resultados):
                if r.get("pendente"):
                    dificeis.append((pp, nome, caminho, r["codigos"]))
                else:
                    try:
                        self._guardar(pp, nome, r)
                    except Exception as e:
                        print(f"⚠️  não consegui guardar {nome}: {e}")
                self.recolher_dificeis()
        except BrokenProcessPool:
            self._reabrir()
            return
        # 2ª passada: só depois que as rápidas acabaram, para não disputar o processador
        for pp, nome, caminho, codigos in dificeis:
            self.na_fila[(pp, nome)] = self.dificil.submit(_ler_dificil, caminho, codigos)
        if dificeis:
            print(f"  ⏳ {len(dificeis)} fotos difíceis ficaram lendo em segundo plano (até {LIMITE_SEGUNDOS} s cada)")

    def recolher_dificeis(self, esperar=False):
        """Guarda as fotos difíceis que já terminaram (sem esperar as outras)."""
        while self.na_fila:
            prontas = [(k, f) for k, f in self.na_fila.items() if f.done()]
            for (pp, nome), fut in prontas:
                del self.na_fila[(pp, nome)]
                try:
                    r = fut.result()
                except BrokenProcessPool:
                    self._reabrir()  # as que estavam na fila são lidas de novo na próxima volta
                    return
                except Exception as e:
                    r = dict(destino="conferir", motivo=f"erro ao ler: {e}", codigo="", codigos="", origem="",
                             vermelho=0, azul=0)
                try:
                    self._guardar(pp, nome, r)
                except Exception as e:
                    print(f"⚠️  não consegui guardar {nome}: {e}")
            if not esperar:
                return
            if not prontas:
                time.sleep(0.2)

    def volta(self, dia):
        pasta_dia = os.path.join(PASTA_FOTOS, dia)
        self.recolher_dificeis()
        if not os.path.isdir(pasta_dia):
            return False
        pessoas = [os.path.join(pasta_dia, p) for p in sorted(os.listdir(pasta_dia))
                   if os.path.isdir(os.path.join(pasta_dia, p))]
        self.pessoas = pessoas
        self.passada_rapida(pessoas)
        self.recolher_dificeis()
        self.insistir()
        return True


def rodar_uma_vez(dia):
    leitor = Leitor()
    try:
        achou = leitor.volta(dia)
        leitor.recolher_dificeis(esperar=True)
        return achou
    finally:
        leitor.fechar()


def main():
    if len(sys.argv) > 1:
        if not rodar_uma_vez(sys.argv[1]):
            print(f"❌ Não achei fotos do dia {sys.argv[1]}.")
        return
    testar_leitor()
    print("✅ Leitura de texto (Tesseract) ligada" if TEM_OCR else "ℹ️  Leitura de texto desligada")
    n = comparar.quantos()
    print("🖼️  Exemplos para comparar: " + ", ".join(f"{n[t]} de {t}" for t in comparar.TIPOS))
    if sum(v >= comparar.MINIMO for v in n.values()) < 2:
        print(f"   (precisa de pelo menos {comparar.MINIMO} fotos em 2 tipos para começar a comparar)")
    leitor = Leitor()
    print(f"🤖 Leitor ligado. Olha as fotos novas a cada {INTERVALO} segundos, lendo {leitor.nucleos} ao mesmo tempo.")
    print(f"   Foto difícil: no máximo {LIMITE_SEGUNDOS} s; se não achar, fica para digitar à mão.")
    if LIMITE_INSISTIR:
        print(f"   Depois, sem foto nova, insiste no que sobrou (até {LIMITE_INSISTIR} s por foto).")
    print("   Para parar, aperte Ctrl + C.")
    try:
        while True:
            try:
                leitor.volta(datetime.date.today().isoformat())
            except Exception as e:
                print("⚠️ ", e)
            # enquanto espera, já vai guardando as difíceis que terminarem
            fim = time.monotonic() + INTERVALO
            while time.monotonic() < fim:
                leitor.recolher_dificeis()
                leitor.insistir()
                time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        leitor.fechar()


if __name__ == "__main__":
    main()
