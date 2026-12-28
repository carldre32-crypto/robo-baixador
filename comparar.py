"""
COMPARA cada foto com os exemplos que você separou, na pasta do robô:
  exemplos/fachada     exemplos/carga     exemplos/encomenda
(também vale "exemplo", nomes no plural e subpastas como carga/imile). Usa o modelo MobileNetV2
(modelo/mobilenetv2.onnx), roda no próprio PC, sem internet.
"""
import os
import cv2
import numpy as np

PASTA = os.path.dirname(os.path.abspath(__file__))
MODELO = os.path.join(PASTA, "modelo", "mobilenetv2.onnx")
TIPOS = ("fachada", "carga", "encomenda")
MINIMO = 5       # exemplos de cada tipo para o tipo valer
VIZINHOS = 7     # quantos exemplos mais parecidos votam
CERTEZA = 0.70   # parte dos votos para decidir (menos que isso = dúvida)
PARECIDO = 0.45  # o exemplo mais parecido precisa ser pelo menos assim
PARECIDA_ENCOMENDA = 0.65  # etiquetas se parecem muito entre si: exige mais

_rede = None
_memoria = {}    # caminho -> (data do arquivo, vetor)
_avisado = False


def _abrir(caminho):
    try:  # fromfile: funciona com acento no nome
        return cv2.imdecode(np.fromfile(caminho, np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        return None


def _vetor(img):
    """Resumo da foto em 1280 números; fotos parecidas dão números parecidos."""
    global _rede
    if _rede is None:
        _rede = cv2.dnn.readNet(MODELO)
    x = cv2.resize(img, (224, 224), interpolation=cv2.INTER_AREA)
    x = cv2.cvtColor(x, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    x = (x - np.float32([0.485, 0.456, 0.406])) / np.float32([0.229, 0.224, 0.225])
    _rede.setInput(x.transpose(2, 0, 1)[None])
    v = _rede.forward().reshape(-1).copy()  # o modelo já termina nas 1280 características
    return v / (np.linalg.norm(v) + 1e-9)


def _tipo(nomes):
    """Descobre o tipo pelo nome das pastas. Ex.: carga/imile, "carga j&t", encomenda, imile."""
    junto = " ".join(nomes).lower()
    for tipo in ("carga", "fachada"):
        if tipo in junto:
            return tipo
    if any(p in junto for p in ("encomenda", "pacote", "etiqueta", "imile", "j&t", "jt")):
        return "encomenda"
    return ""


def _arquivos():
    for raiz in ("exemplos", "exemplo"):
        base = os.path.join(PASTA, raiz)
        for pasta, _, fotos in os.walk(base):
            relativo = os.path.relpath(pasta, base)
            tipo = _tipo(relativo.split(os.sep)) if relativo != "." else ""
            if tipo:
                for f in fotos:
                    if f.lower().endswith((".jpg", ".jpeg", ".png", ".jfif", ".webp")):
                        yield tipo, os.path.join(pasta, f)


def _exemplos():
    tipos, vetores = [], []
    for tipo, caminho in _arquivos():
        try:
            data = os.path.getmtime(caminho)
            if _memoria.get(caminho, (None,))[0] != data:
                img = _abrir(caminho)
                if img is None:
                    continue
                _memoria[caminho] = (data, _vetor(img))
        except Exception as e:
            global _avisado
            if not _avisado:
                _avisado = True
                print(f"⚠️  não consegui comparar com os exemplos: {type(e).__name__}: {e}")
            continue
        tipos.append(tipo)
        vetores.append(_memoria[caminho][1])
    return tipos, vetores


def quantos():
    """Quantos exemplos há de cada tipo (para avisar quando o robô liga)."""
    n = dict.fromkeys(TIPOS, 0)
    for tipo, _ in _arquivos():
        n[tipo] += 1
    return n


def parecida_com(img):
    """"fachada", "carga", "encomenda" ou "" (sem exemplos suficientes ou em dúvida)."""
    if not os.path.exists(MODELO):
        return ""
    tipos, vetores = _exemplos()
    valem = {t for t in TIPOS if tipos.count(t) >= MINIMO}
    if len(valem) < 2:  # com um tipo só, tudo pareceria com ele
        return ""
    pares = [(t, v) for t, v in zip(tipos, vetores) if t in valem]
    notas = np.stack([v for _, v in pares]) @ _vetor(img)
    melhores = np.argsort(notas)[::-1][:VIZINHOS]
    if notas[melhores[0]] < PARECIDO:
        return ""
    votos = dict.fromkeys(valem, 0.0)
    for i in melhores:
        votos[pares[i][0]] += float(max(notas[i], 0)) ** 4  # os mais parecidos pesam mais
    tipo = max(votos, key=votos.get)
    if tipo == "encomenda" and notas[melhores[0]] < PARECIDA_ENCOMENDA:
        return ""
    return tipo if votos[tipo] >= CERTEZA * sum(votos.values()) else ""
