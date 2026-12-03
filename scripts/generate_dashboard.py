#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Estudo de Oportunidades de Shift-Left SNOC - extração D-1 do Jira Cloud.
O que este script faz:
  1. Busca os chamados no Jira (/rest/api/3/search/jql), separando as áreas pela
     Fila Equipe do Catálogo de Serviços. Cada área é buscada em janelas mensais,
     várias ao mesmo tempo, para reduzir o tempo de execução:
       - Gerência de Sistemas ............ coordenações EI-86184 e EI-86185 + fila "Equipe Sistemas"
       - Gerência de Transformação Digital coordenações EI-86182 e EI-25793
       - SNOC ............................ tudo o que está na Fila Equipe SNOC, com qualquer responsável
  2. Busca em lote (/rest/api/3/changelog/bulkfetch) só o histórico de Fila Equipe e
     Responsável, e monta as passagens usadas no modo "Atendimentos".
  3. Grava tudo no bloco <script id="dados-painel"> do template, no formato que o painel
     espera (meta, filas, snoc, tickets). A classificação dos motivos, a janela 24x7 e os
     feriados do RJ são aplicados pelo próprio painel.
  4. Confere o HTML gerado. Se os dados reais não estiverem lá, a execução falha e o
     GitHub Pages não publica a versão de demonstração.
  5. Lê as correções manuais da curadoria em scripts/gabarito.csv (chave;motivo) e as
     envia ao painel. Um chamado corrigido nunca é reclassificado pela automação.
  6. Lê as regras de classificação em scripts/taxonomia_regras.json, confere cada regra e
     envia ao painel. O painel classifica com essas regras (as embutidas são só reserva).
Incidente de Monitoração: só é extraído quando foi tratado por alguém (tem ou já teve
responsável, tem vínculo com outro ticket ou tem ticket pai). Alertas automáticos sem
responsável e sem vínculo ficam fora. Para trazer todos, use MONITORACAO_TODOS=1.
Tipo de ticket: o nome do tipo de item do Jira é enviado sem agrupar. "Incidente de
Monitoração" continua sendo um tipo próprio; o painel abre filtrado em
"Requisição de Serviço" + "Incidente" e os demais tipos ficam disponíveis no filtro.
"""

import json
import os
import re
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import requests
from requests.auth import HTTPBasicAuth

BRT = timezone(timedelta(hours=-3))

# ---------------------------------------------------------------------------
# Configuração
# ---------------------------------------------------------------------------
JIRA_BASE_URL = (os.getenv("JIRA_BASE_URL") or "https://grupolight.atlassian.net").strip().rstrip("/")
JIRA_USER_EMAIL = (os.getenv("JIRA_USER_EMAIL") or "").strip()
JIRA_API_TOKEN = (os.getenv("JIRA_API_TOKEN") or "").strip()

TEMPLATE_PATH = os.getenv("TEMPLATE_PATH", "template/index_template.html")
OUTPUT_PATH = os.getenv("OUTPUT_PATH", "public/index.html")
GABARITO_PATH = os.getenv("GABARITO_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "gabarito.csv"))
TAXONOMIA_PATH = os.getenv("TAXONOMIA_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "taxonomia_regras.json"))

DATA_INICIO = "2026-01-01"
PRIORIDADES = '("Baixa", "Média", "Low", "Medium")'
DESC_MAX = int(os.getenv("DESC_MAX", "200"))       # caracteres da descrição enviados ao painel (0 = não enviar)
MAX_WORKERS = int(os.getenv("JIRA_WORKERS", "4"))  # consultas simultâneas ao Jira

# Incidente de Monitoração entra só se alguém tratou: tem ou já teve responsável, tem vínculo
# com outro ticket ou tem ticket pai. Conferido no Jira em 03/12/2026: de 85.896 alertas no
# escopo, 367 atendem a essa regra.
TIPO_MONITORACAO = "Incidente de Monitoração"
EXCLUSAO_MONITORACAO = (
    f'NOT (issuetype = "{TIPO_MONITORACAO}" AND assignee is EMPTY AND NOT assignee CHANGED '
    'AND issueLinkType is EMPTY AND parent is EMPTY)'
)
MONITORACAO_TODOS = os.getenv("MONITORACAO_TODOS", "0") == "1"

# Campos do Jira (conferidos na instância grupolight)
CF_FILA_ATUAL = "customfield_12014"   # Fila Equipe (Atual) - texto
CF_FILA_ASSETS = "customfield_10238"  # Fila Equipe - objeto do Catálogo (usado no histórico)
CF_PORTFOLIO = "customfield_12009"    # Portfolio de Servicos (Atual)
CF_SERVICO = "customfield_12010"      # Servico (Atual)
CF_ATIVIDADE = "customfield_12012"    # Atividade (Atual)

FIELDS = [
    "summary", "issuetype", "priority", "status",
    "created", "resolutiondate", "assignee",
    CF_FILA_ATUAL, CF_PORTFOLIO, CF_SERVICO, CF_ATIVIDADE,
]
if DESC_MAX > 0:
    FIELDS.append("description")

GER_SIS = "Gerência de Sistemas"
GER_TD = "Gerência de Transformação Digital"
GER_SNOC = "SNOC"

# Colaboradores do SNOC (planilha Equipe SNOC 17/11/2026).
# "inicio" = mês de admissão, ou 01/01/2026 se a admissão for anterior.
SNOC = [
    {"nome": "Alana", "inicio": "2026-01-01", "contas": ["712020:655fe963-0a05-4ff8-8081-3e0bafc32cdb"]},
    {"nome": "Isabelle", "inicio": "2026-01-01", "contas": ["712020:041459b8-5343-46de-bf97-b31188015a73", "712020:dd65b1ce-cc3d-4484-9f88-d48ff50a9cdf"]},
    {"nome": "Leonardo", "inicio": "2026-01-01", "contas": ["712020:80b24cd7-dd46-43c5-9e81-ba99725d53dd"]},
    {"nome": "Ludmilla", "inicio": "2026-01-01", "contas": ["712020:5bd6dba2-40a3-46b5-a83f-cf00db09fd8b"]},
    {"nome": "Claudio", "inicio": "2026-01-01", "contas": ["712020:b251d16c-6412-4110-8277-b53c362391d5"]},
    {"nome": "Kevin Abrão", "inicio": "2026-01-01", "contas": ["712020:140a052f-523f-4658-bd2b-4f8e71d27b9d"]},
    {"nome": "Luiz Fernando", "inicio": "2026-01-01", "contas": ["712020:783c9ee1-41c1-49eb-a13c-fcf827cff583"]},
    {"nome": "Matheus", "inicio": "2026-01-01", "contas": ["712020:dae2d8d3-beeb-4fd5-aa1b-37f28fd677af"]},
    {"nome": "Micheline", "inicio": "2026-01-01", "contas": ["712020:f583790a-8b5f-4c33-9ee6-0834d539fed5"]},
    {"nome": "Robson", "inicio": "2026-01-01", "contas": ["712020:95dbe47c-974e-45e4-8196-e23b9bb381bc"]},
    {"nome": "Vitor", "inicio": "2026-01-01", "contas": ["712020:adf44aaf-bf0f-4489-92e9-deaf9d4c4ff3"]},
    {"nome": "Catia", "inicio": "2026-04-01", "contas": ["712020:354b19ea-d3ab-46cf-b7ab-89d2e82d093c"]},
    {"nome": "Denison", "inicio": "2026-04-01", "contas": ["712020:d4659e8f-6477-4162-8180-5ce658703edc"]},
    {"nome": "Isaac", "inicio": "2026-04-01", "contas": ["712020:f7fbde81-6bc7-4311-9ce0-7e36ea87bc0f"]},
    {"nome": "Gelson", "inicio": "2026-05-01", "contas": ["712020:f553e529-a76f-4a57-9300-ce146501edb2"]},
    {"nome": "Guilherme", "inicio": "2026-05-01", "contas": ["712020:f264a2b9-9d56-42b0-9b73-f383ed3727ba"]},
    {"nome": "Hagar", "inicio": "2026-06-01", "contas": ["712020:155007e8-ab9d-43f3-9cb5-4a023c7a8ded"]},
    {"nome": "Kevin Rodrigues", "inicio": "2026-06-01", "contas": ["712020:340e3e9a-011c-4ad6-be1d-6be2853ae88b"]},
    {"nome": "Aline", "inicio": "2026-07-01", "contas": ["712020:60e8d181-77fc-4942-aba8-77448ad13bc2"]},
    {"nome": "Anael", "inicio": "2026-08-01", "contas": ["6319fc7655b0a9e29f1c897c", "70121:f9748a51-787e-40f6-bf4b-a011f34c7f65"]},
    {"nome": "Edson", "inicio": "2026-09-01", "contas": ["712020:5ed86317-2c80-4b93-bc79-3d39a19ba020", "712020:e82aad02-06a8-41b5-ac5f-baa93f16bd4a"]},
]

AQL = 'aqlFunction("objectType = Equipe AND {}")'
ESCOPOS = [
    (GER_SIS, f'"Fila Equipe" in {AQL.format("CoordenacaoTI.Key IN (EI-86184, EI-86185)")}'),
    (GER_SIS, f'"Fila Equipe" in {AQL.format("objectId = 34090")}'),  # Equipe Sistemas (sem coordenação no catálogo)
    (GER_TD, f'"Fila Equipe" in {AQL.format("CoordenacaoTI.Key IN (EI-86182, EI-25793)")}'),
    (GER_SNOC, f'"Fila Equipe" in {AQL.format("objectId = 51747")}'),  # Fila SNOC, com qualquer responsável
]

# Regra combinada: o que está na Fila Equipe SNOC conta para o SNOC mesmo quando o
# responsável não é um dos colaboradores da planilha. O template aprovado descartava
# esses casos; o script aplica o ajuste no HTML gerado (o template no repositório não muda).
AJUSTES_TEMPLATE = [
    (
        'if(fa==="SNOC"){const col=snocAt(t.responsavel,c);if(!col){DIAG.foraBase++;continue;}area=AREA.SNOC;colab=col;}',
        'if(fa==="SNOC"){area=AREA.SNOC;colab=snocAt(t.responsavel,c)||NAO_SNOC;}',
    ),
    (
        'else if(pa==="SNOC"){const col=snocAt(p.responsavel,c);if(!col){DIAG.passIgnoradas++;continue;}pArea=AREA.SNOC;pCol=col;}',
        'else if(pa==="SNOC"){pArea=AREA.SNOC;pCol=snocAt(p.responsavel,c)||NAO_SNOC;}',
    ),
]


def log(msg=""):
    print(msg, flush=True)


def falhar(msg):
    print(f"ERRO: {msg}", file=sys.stderr, flush=True)
    sys.exit(1)


# ---------------------------------------------------------------------------
# Chamadas à API (uma sessão por thread, com nova tentativa automática)
# ---------------------------------------------------------------------------
_local = threading.local()


def _sessao():
    s = getattr(_local, "s", None)
    if s is None:
        s = requests.Session()
        s.auth = HTTPBasicAuth(JIRA_USER_EMAIL, JIRA_API_TOKEN)
        s.headers.update({"Accept": "application/json", "Content-Type": "application/json"})
        _local.s = s
    return s


def post(path, body, tentativas=6):
    url = f"{JIRA_BASE_URL}{path}"
    for n in range(1, tentativas + 1):
        try:
            r = _sessao().post(url, json=body, timeout=120)
        except requests.RequestException as e:
            if n == tentativas:
                falhar(f"falha de rede em {path}: {e}")
            time.sleep(min(60, 5 * n))
            continue
        if r.status_code == 200:
            return r.json()
        if r.status_code in (429, 500, 502, 503, 504) and n < tentativas:
            try:
                espera = max(1, int(float(r.headers.get("Retry-After", ""))))
            except (TypeError, ValueError):
                espera = min(60, 5 * n)
            log(f"  Jira respondeu {r.status_code} em {path}; nova tentativa em {espera}s...")
            time.sleep(espera)
            continue
        falhar(f"Jira respondeu {r.status_code} em {path}: {r.text[:800]}")


def janelas_mensais():
    a = date.fromisoformat(DATA_INICIO)
    fim = datetime.now(BRT).date() + timedelta(days=1)
    while a <= fim:
        b = date(a.year + (a.month == 12), a.month % 12 + 1, 1)
        yield a.isoformat(), b.isoformat()
        a = b


def buscar_janela(tarefa):
    area, clausula, ini, fim = tarefa
    filtro_mon = "" if MONITORACAO_TODOS else f" AND {EXCLUSAO_MONITORACAO}"
    jql = (f'created >= "{ini}" AND created < "{fim}" AND priority in {PRIORIDADES} '
           f'AND {clausula}{filtro_mon} ORDER BY created ASC')
    issues, token, vistos = [], None, set()
    while True:
        body = {"jql": jql, "fields": FIELDS, "maxResults": 1000}
        if token:
            body["nextPageToken"] = token
        data = post("/rest/api/3/search/jql", body) or {}
        lote = data.get("issues") or []
        issues.extend(lote)
        novo = data.get("nextPageToken")
        if not lote or data.get("isLast") or not novo or novo in vistos:
            break
        vistos.add(novo)
        token = novo
    log(f"  [{area}] {ini[:7]}: {len(issues)} chamados")
    return area, issues


def instante(v):
    """Converte o horário do Jira (ISO com -0300, Z ou +00:00) para datetime, para ordenar com segurança."""
    if not v:
        return datetime.min.replace(tzinfo=timezone.utc)
    v = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", str(v).replace("Z", "+00:00"))
    try:
        return datetime.fromisoformat(v)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def iso(v):
    """Padroniza para ISO 8601 com dois-pontos no fuso (-03:00), que todos os navegadores leem."""
    if not v:
        return None
    d = instante(v)
    return None if d.year == 1 else d.isoformat(timespec="seconds")


def para_iso(v):
    """O histórico pode vir como texto ISO ou como número (segundos ou milissegundos)."""
    if isinstance(v, (int, float)):
        seg = v / 1000 if v > 1e11 else v
        return datetime.fromtimestamp(seg, tz=timezone.utc).isoformat()
    return v


def historico_lote(ids):
    """Histórico de Responsável e Fila Equipe de até 1.000 chamados."""
    hist, token, vistos = {}, None, set()
    while True:
        body = {"issueIdsOrKeys": ids, "fieldIds": ["assignee", CF_FILA_ASSETS], "maxResults": 1000}
        if token:
            body["nextPageToken"] = token
        data = post("/rest/api/3/changelog/bulkfetch", body) or {}
        for log_issue in data.get("issueChangeLogs") or []:
            iid = str(log_issue.get("issueId"))
            for h in log_issue.get("changeHistories") or []:
                if isinstance(h, dict):
                    hist.setdefault(iid, []).append(
                        {"created": iso(para_iso(h.get("created"))),
                         "items": [i for i in (h.get("items") or []) if isinstance(i, dict)]}
                    )
        novo = data.get("nextPageToken")
        if not novo or novo in vistos:
            break
        vistos.add(novo)
        token = novo
    return hist


def buscar_historico(ids):
    lotes = [ids[i:i + 1000] for i in range(0, len(ids), 1000)]
    log(f"Buscando histórico de fila e responsável em {len(lotes)} lotes, {MAX_WORKERS} ao mesmo tempo...")
    hist, feitos = {}, 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        for parcial in ex.map(historico_lote, lotes):
            for k, v in parcial.items():
                hist.setdefault(k, []).extend(v)
            feitos += 1
            log(f"  histórico: lote {feitos} de {len(lotes)}")
    return hist


# ---------------------------------------------------------------------------
# Transformações
# ---------------------------------------------------------------------------
def texto_adf(no, limite):
    if not limite or not no:
        return ""
    partes = []

    def andar(n):
        if sum(len(p) for p in partes) >= limite:
            return
        if isinstance(n, dict):
            if n.get("type") == "text":
                partes.append(n.get("text", ""))
            for filho in n.get("content") or []:
                andar(filho)
            if n.get("type") in ("paragraph", "heading", "listItem"):
                partes.append(" ")
        elif isinstance(n, list):
            for filho in n:
                andar(filho)

    if isinstance(no, str):
        return no[:limite]
    andar(no)
    return re.sub(r"\s+", " ", "".join(partes)).strip()[:limite]


# Só traduz nomes em inglês que tenham equivalente exato. Não agrupa por trecho do nome:
# "Incidente de Monitoração" precisa continuar separado de "Incidente".
TIPOS_EN = {
    "service request": "Requisição de Serviço",
    "incident": "Incidente",
    "problem": "Problema",
    "sub-task": "Sub-tarefa",
    "subtask": "Sub-tarefa",
}


def tipo_pt(nome):
    nome = (nome or "").strip()
    return TIPOS_EN.get(nome.lower(), nome)


def carregar_gabarito():
    """Lê scripts/gabarito.csv (separador ; ou ,). Colunas: chave;motivo[;revisado_por;data]."""
    import csv
    if not os.path.exists(GABARITO_PATH):
        log(f"Gabarito não encontrado em {GABARITO_PATH}: nenhuma correção manual aplicada.")
        return {}
    with open(GABARITO_PATH, encoding="utf-8-sig", newline="") as fh:
        texto = fh.read()
    sep = ";" if texto.count(";") >= texto.count(",") else ","
    gab = {}
    for i, linha in enumerate(csv.reader(texto.splitlines(), delimiter=sep), start=1):
        if not linha or not linha[0].strip() or linha[0].strip().startswith("#"):
            continue
        chave = linha[0].strip().upper()
        if i == 1 and chave in ("CHAVE", "KEY"):
            continue
        motivo = linha[1].strip() if len(linha) > 1 else ""
        if not re.match(r"^[A-Z][A-Z0-9_]+-\d+$", chave) or not motivo:
            log(f"  AVISO gabarito linha {i}: ignorada (chave ou motivo inválido): {linha}")
            continue
        gab[chave] = motivo
    log(f"Gabarito carregado: {len(gab)} correções manuais.")
    return gab


TIERS_OK = ("QW", "PI", "ME", "NA")


def _tier(v):
    """Aceita QW/PI/ME, 0/1/2 (formato antigo) ou texto ("Quick Win (Absorver)")."""
    if isinstance(v, bool):
        return "NA"
    if isinstance(v, (int, float)):
        return {0: "QW", 1: "PI", 2: "ME"}.get(int(v), "NA")
    t = str(v or "").strip()
    if t.upper() in TIERS_OK:
        return t.upper()
    x = t.lower()
    if "quick" in x:
        return "QW"
    if "piloto" in x:
        return "PI"
    if "manter" in x or "especialista" in x:
        return "ME"
    return "NA"


def _sem_acento(t):
    import unicodedata
    t = unicodedata.normalize("NFD", str(t or ""))
    return "".join(c for c in t if unicodedata.category(c) != "Mn").lower().strip()


def carregar_taxonomia():
    """Lê scripts/taxonomia_regras.json e devolve a taxonomia conferida, no formato do painel.
    - Arquivo ausente: aviso no log; o painel usa as regras embutidas.
    - JSON inválido: a execução falha (o site continua com a versão anterior), com linha e coluna do erro.
    - Regra inválida: é ignorada, com aviso no log.
    Também aceita o formato antigo (tier 0/1/2 e "condicoes": {"servico", "keywords"}).
    """
    if not os.path.exists(TAXONOMIA_PATH):
        log(f"AVISO: {TAXONOMIA_PATH} não encontrado. O painel usará as regras embutidas.")
        return None
    with open(TAXONOMIA_PATH, encoding="utf-8-sig") as fh:
        texto = fh.read()
    try:
        cfg = json.loads(texto)
    except ValueError as e:
        falhar(f"taxonomia_regras.json não é um JSON válido ({e}). Corrija o arquivo; "
               "o site continua com a versão anterior até a próxima execução sem erro.")
    if not isinstance(cfg, dict):
        falhar("taxonomia_regras.json precisa ser um objeto JSON com a lista \"regras\".")

    sistemas = {}
    for cod, si in (cfg.get("sistemas") or {}).items():
        if isinstance(si, dict):
            servicos = [str(x).strip() for x in (si.get("servicos") or []) if str(x).strip()]
            sistemas[str(cod)] = {"nome": str(si.get("nome") or cod), "servicos": servicos}

    regras, ids, avisos = [], set(), 0
    for n, r in enumerate(cfg.get("regras") or [], start=1):
        if not isinstance(r, dict):
            log(f"  AVISO taxonomia: item {n} da lista de regras não é um objeto; ignorado.")
            avisos += 1
            continue
        cond = r.get("condicoes") or {}
        rid = str(r.get("id") or f"R{n:03d}").strip()
        motivo = str(r.get("motivo") or "").strip()
        keywords = [_sem_acento(k) for k in (r.get("keywords") or cond.get("keywords") or []) if _sem_acento(k)]
        cod = str(r.get("sistema") or "").strip()
        servicos = [str(x).strip() for x in (r.get("servicos") or cond.get("servico") or []) if str(x).strip()]
        if not servicos and cod in sistemas:
            servicos = sistemas[cod]["servicos"]
        erro = None
        if not motivo:
            erro = "sem motivo"
        elif len(motivo) > 40:
            log(f"  AVISO taxonomia {rid}: motivo com mais de 40 caracteres ({len(motivo)}). Mantido, mas revise o nome.")
        if not erro and not keywords:
            erro = "sem palavras-chave"
        if not erro and not servicos:
            erro = f"sem serviço (o código de sistema '{cod}' não existe em \"sistemas\")"
        if not erro and rid in ids:
            erro = "id repetido"
        if erro:
            log(f"  AVISO taxonomia {rid}: regra ignorada ({erro}).")
            avisos += 1
            continue
        ids.add(rid)
        fit = r.get("fit_snoc", r.get("fit", 0))
        try:
            fit = max(0, min(100, int(fit)))
        except (TypeError, ValueError):
            fit = 0
        regra = {"id": rid, "motivo": motivo, "grupo": str(r.get("grupo") or "Sem grupo"),
                 "tier": _tier(r.get("tier")), "fit_snoc": fit, "sistema": cod, "keywords": keywords}
        if r.get("servicos") or cond.get("servico") or cod not in sistemas:
            regra["servicos"] = servicos
        regras.append(regra)

    catalogo = {}
    for atividade, v in (cfg.get("catalogo") or {}).items():
        if isinstance(v, list) and len(v) >= 2:
            v = {"motivo": v[0], "grupo": v[1], "tier": v[2] if len(v) > 2 else "NA", "fit_snoc": v[3] if len(v) > 3 else 0}
        if not isinstance(v, dict) or not str(v.get("motivo") or "").strip():
            log(f"  AVISO taxonomia: atividade de catálogo '{atividade}' ignorada (sem motivo).")
            avisos += 1
            continue
        catalogo[_sem_acento(atividade)] = {"motivo": str(v["motivo"]).strip(), "grupo": str(v.get("grupo") or "Catálogo"),
                                            "tier": _tier(v.get("tier")), "fit_snoc": v.get("fit_snoc", v.get("fit", 0))}

    if not regras:
        log("AVISO: nenhuma regra válida em taxonomia_regras.json. O painel usará as regras embutidas.")
        return None
    versao = str(cfg.get("versao") or "?")
    data = str(cfg.get("data_atualizacao") or cfg.get("data") or "")[:10]
    por_tier = {t: sum(1 for r in regras if r["tier"] == t) for t in TIERS_OK}
    log(f"Taxonomia v{versao} ({data or 'sem data'}): {len(regras)} regras válidas "
        f"(QW {por_tier['QW']}, PI {por_tier['PI']}, ME {por_tier['ME']}, sem tier {por_tier['NA']}), "
        f"{len(catalogo)} atividades de catálogo, {avisos} avisos.")
    return {"versao": versao, "data_atualizacao": data, "sistemas": sistemas,
            "regras": regras, "catalogo": catalogo}


def nome_valor(v):
    if isinstance(v, dict):
        return v.get("value") or v.get("name") or v.get("label") or ""
    if isinstance(v, list):
        return ", ".join(nome_valor(x) for x in v if x)
    return v or ""


def limpar_fila(s):
    # O histórico do campo de Assets pode trazer "Nome (EI-123)"; ficamos só com o nome.
    return re.sub(r"\s*\((EI|IT|CDS)-\d+\)\s*$", "", (s or "").strip())


def montar_passagens(criado, resolvido, fila_atual, resp_atual, historico):
    """Uma passagem = período contínuo com a mesma Fila Equipe e o mesmo Responsável."""
    eventos = sorted(historico or [], key=lambda h: instante(h.get("created")))
    fila_ini = resp_ini = None
    achou_fila = achou_resp = False
    for h in eventos:
        for it in h["items"]:
            fid = it.get("fieldId") or it.get("field")
            if fid == CF_FILA_ASSETS and not achou_fila:
                fila_ini, achou_fila = limpar_fila(it.get("fromString")), True
            elif fid == "assignee" and not achou_resp:
                resp_ini, achou_resp = it.get("from"), True
    fila = fila_ini if achou_fila else fila_atual
    resp = resp_ini if achou_resp else resp_atual

    passagens, inicio = [], criado
    for h in eventos:
        nova_fila, novo_resp = fila, resp
        for it in h["items"]:
            fid = it.get("fieldId") or it.get("field")
            if fid == CF_FILA_ASSETS:
                nova_fila = limpar_fila(it.get("toString"))
            elif fid == "assignee":
                novo_resp = it.get("to")
        if (nova_fila, novo_resp) != (fila, resp):
            if fila:
                passagens.append({"fila": fila, "responsavel": resp or "", "inicio": inicio, "fim": h["created"]})
            fila, resp, inicio = nova_fila, novo_resp, h["created"]
    if fila:
        passagens.append({"fila": fila, "responsavel": resp or "", "inicio": inicio, "fim": resolvido})
    return passagens


def montar_ticket(it, historico):
    f = it.get("fields") or {}
    criado = iso(f.get("created"))
    resolvido = iso(f.get("resolutiondate"))
    fila = nome_valor(f.get(CF_FILA_ATUAL)) or "(Sem Fila Equipe)"
    resp = (f.get("assignee") or {}).get("accountId") or ""
    return {
        "key": it.get("key"),
        "resumo": f.get("summary") or "",
        "descricao": texto_adf(f.get("description"), DESC_MAX),
        "tipo": tipo_pt((f.get("issuetype") or {}).get("name")),
        "prioridade": (f.get("priority") or {}).get("name") or "",
        "criado": criado,
        "resolvido": resolvido,
        "status": (f.get("status") or {}).get("name") or "",
        "fila": fila,
        "responsavel": resp,
        "portfolio": nome_valor(f.get(CF_PORTFOLIO)),
        "servico": nome_valor(f.get(CF_SERVICO)),
        "atividade": nome_valor(f.get(CF_ATIVIDADE)),
        "passagens": montar_passagens(criado, resolvido, fila, resp, historico),
    }


# ---------------------------------------------------------------------------
# Gravação no template e conferência
# ---------------------------------------------------------------------------
BLOCO = re.compile(r'(<script[^>]*id="dados-painel"[^>]*>)(.*?)(</script>)', re.S)


def gravar_html(payload):
    if not os.path.exists(TEMPLATE_PATH):
        falhar(f"template não encontrado em '{TEMPLATE_PATH}'.")
    with open(TEMPLATE_PATH, encoding="utf-8") as fh:
        html = fh.read()
    if not BLOCO.search(html):
        falhar('o template não tem o bloco <script type="application/json" id="dados-painel">. '
               "Confira se o arquivo é a versão aprovada do painel.")

    for antes, depois in AJUSTES_TEMPLATE:
        if antes in html:
            html = html.replace(antes, depois, 1)
            log("  Regra aplicada: Fila SNOC conta com qualquer responsável.")
        elif depois not in html:
            log("  AVISO: trecho da regra da Fila SNOC não encontrado no template; o painel usará a regra antiga.")

    # "</" vira "<\/" para que nenhum texto de chamado feche o bloco <script> antes da hora.
    # A troca usa função (lambda) para que barras invertidas do JSON não sejam reinterpretadas.
    dados = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = BLOCO.sub(lambda m: m.group(1) + dados + m.group(3), html, count=1)

    os.makedirs(os.path.dirname(OUTPUT_PATH) or ".", exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as fh:
        fh.write(html)
    return len(html.encode("utf-8"))


def conferir_html(esperados, regras_esperadas=0):
    """Relê o arquivo gerado e garante que o painel vai abrir com os dados reais."""
    with open(OUTPUT_PATH, encoding="utf-8") as fh:
        m = BLOCO.search(fh.read())
    if not m:
        falhar("o bloco dados-painel sumiu do HTML gerado.")
    try:
        j = json.loads(m.group(2))
    except ValueError as e:
        falhar(f"os dados gravados no HTML não são um JSON válido ({e}). O painel cairia na demonstração.")
    n = len(j.get("tickets") or [])
    if n != esperados or (j.get("meta") or {}).get("demo"):
        falhar(f"o HTML gerado tem {n} chamados, mas eram esperados {esperados}. O painel cairia na demonstração.")
    if any(str(t.get("key", "")).startswith("DEMO-") for t in j["tickets"][:50]):
        falhar("o HTML gerado ainda contém chaves DEMO-.")
    n_reg = len((j.get("taxonomia") or {}).get("regras") or [])
    if n_reg != regras_esperadas:
        falhar(f"o HTML gerado tem {n_reg} regras de taxonomia, mas eram esperadas {regras_esperadas}.")
    log(f"  Conferência do HTML: OK ({n} chamados reais e {n_reg} regras de taxonomia no bloco de dados).")


# ---------------------------------------------------------------------------
# Execução
# ---------------------------------------------------------------------------
def main():
    inicio_exec = time.time()
    if not JIRA_USER_EMAIL or not JIRA_API_TOKEN:
        falhar("secrets JIRA_USER_EMAIL e/ou JIRA_API_TOKEN não configurados.")

    tarefas = [(area, clausula, ini, fim) for area, clausula in ESCOPOS for ini, fim in janelas_mensais()]
    taxonomia = carregar_taxonomia()
    log("Incidente de Monitoração: " + ("todos os alertas (MONITORACAO_TODOS=1)." if MONITORACAO_TODOS
        else "somente os tratados por alguém (responsável atual ou anterior, vínculo ou ticket pai)."))
    log(f"Buscando chamados: {len(ESCOPOS)} escopos x {len(tarefas) // len(ESCOPOS)} meses, "
        f"{MAX_WORKERS} consultas ao mesmo tempo...")
    for area, clausula in ESCOPOS:
        log(f"  [{area}] {clausula}")

    issues, area_de, filas = {}, {}, {}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        resultados = list(ex.map(buscar_janela, tarefas))
    for area, lote in resultados:
        for it in lote:
            iid = str(it.get("id") or "")
            if not iid or not it.get("key"):
                continue
            issues[iid] = it
            area_de[iid] = area
            fila = nome_valor((it.get("fields") or {}).get(CF_FILA_ATUAL))
            if fila:
                filas.setdefault(fila, area)

    if not issues:
        falhar("nenhum chamado retornado. Confira as permissões do token e os JQL acima.")
    log(f"Busca concluída: {len(issues)} chamados únicos ({time.time() - inicio_exec:.0f}s).")

    historico = buscar_historico(list(issues.keys()))

    log("Montando os dados do painel...")
    tickets = [montar_ticket(it, historico.get(iid)) for iid, it in issues.items()]
    gabarito = carregar_gabarito()
    aplicadas = 0
    for t in tickets:
        motivo = gabarito.get(str(t.get("key") or "").upper())
        if motivo:
            t["correcao_manual"] = motivo
            aplicadas += 1
    if gabarito:
        log(f"  Correções manuais aplicadas: {aplicadas} de {len(gabarito)} "
            f"(as demais chaves não estão no escopo do painel).")
    por_tipo = {}
    for t in tickets:
        por_tipo[t["tipo"] or "(sem tipo)"] = por_tipo.get(t["tipo"] or "(sem tipo)", 0) + 1
    n_pass = sum(len(t["passagens"]) for t in tickets)

    payload = {
        "meta": {
            "demo": False,
            "gerado_em": datetime.now(BRT).isoformat(timespec="seconds"),
            "periodo_inicio": DATA_INICIO,
            "jira_base": f"{JIRA_BASE_URL}/browse/",
            "taxonomia_versao": taxonomia["versao"] if taxonomia else "1.1 (embutida)",
            "taxonomia_data": taxonomia["data_atualizacao"] if taxonomia else "2026-11-29",
            "monitoracao": "todos" if MONITORACAO_TODOS else "somente tratados",
        },
        "filas": [{"nome": n, "gerencia": g} for n, g in sorted(filas.items())],
        "snoc": SNOC,
        "tickets": tickets,
    }
    if taxonomia:
        payload["taxonomia"] = taxonomia
    tamanho = gravar_html(payload)
    conferir_html(len(tickets), len(taxonomia["regras"]) if taxonomia else 0)

    por_area = {}
    for iid in issues:
        por_area[area_de[iid]] = por_area.get(area_de[iid], 0) + 1
    log("\n==================================================")
    log("Painel gerado com sucesso.")
    for a in (GER_SIS, GER_TD, GER_SNOC):
        log(f"  {a}: {por_area.get(a, 0)} chamados")
    log(f"  Total de chamados únicos: {len(tickets)}")
    log("  Por tipo de ticket:")
    for nome, n in sorted(por_tipo.items(), key=lambda x: -x[1]):
        log(f"    {nome}: {n}")
    log(f"  Incidentes de Monitoração mantidos: {por_tipo.get(TIPO_MONITORACAO, 0)}")
    log(f"  Passagens (atendimentos): {n_pass}")
    log(f"  Filas mapeadas: {len(filas)}")
    log(f"  Tamanho de {OUTPUT_PATH}: {tamanho / 1024 / 1024:.1f} MB")
    log(f"  Tempo total: {(time.time() - inicio_exec) / 60:.1f} min")
    log("==================================================")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        sys.stdout.flush()
        sys.exit(1)
