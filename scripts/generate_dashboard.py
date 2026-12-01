#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Estudo de Oportunidades de Shift-Left SNOC — Extrator D-1 Jira Cloud
Consulta a API REST oficial (/rest/api/3/search/jql), analisa o histórico de passagens,
aplica a taxonomia determinística e classifica os atendimentos nas janelas 24x7 (Feriados RJ).
Gera o payload em memória e injeta diretamente em public/index.html.
"""

import os
import sys
import json
import re
from datetime import datetime, timezone, timedelta
import requests
from requests.auth import HTTPBasicAuth

# Fuso horário oficial de Brasília (UTC-3)
BRT = timezone(timedelta(hours=-3))

# ---------------------------------------------------------------------------
# 1. Conexão com o Jira Cloud (Secrets do GitHub Actions)
# ---------------------------------------------------------------------------
JIRA_BASE_URL = os.getenv("JIRA_BASE_URL", "https://grupolight.atlassian.net").rstrip("/")
JIRA_USER_EMAIL = os.getenv("JIRA_USER_EMAIL")
JIRA_API_TOKEN = os.getenv("JIRA_API_TOKEN")

if not JIRA_USER_EMAIL or not JIRA_API_TOKEN:
    print("ERRO CRÍTICO: Secrets JIRA_USER_EMAIL ou JIRA_API_TOKEN não configurados.", file=sys.stderr)
    sys.exit(1)

AUTH = HTTPBasicAuth(JIRA_USER_EMAIL.strip(), JIRA_API_TOKEN.strip())
HEADERS = {
    "Accept": "application/json",
    "Content-Type": "application/json"
}

# ---------------------------------------------------------------------------
# 2. Calendário Oficial de Feriados RJ 2026 (Lei Estadual 5.198/2008 e Nacionais)
# ---------------------------------------------------------------------------
FERIADOS_RJ_2026 = {
    "2026-01-01",  # Confraternização Universal
    "2026-02-16",  # Segunda-feira de Carnaval
    "2026-02-17",  # Terça-feira de Carnaval
    "2026-02-18",  # Quarta-feira de Cinzas
    "2026-04-03",  # Sexta-feira Santa
    "2026-04-21",  # Tiradentes
    "2026-04-23",  # São Jorge (Feriado Estadual RJ)
    "2026-05-01",  # Dia Mundial do Trabalho
    "2026-06-04",  # Corpus Christi
    "2026-09-07",  # Independência do Brasil
    "2026-10-12",  # Nossa Senhora Aparecida
    "2026-11-02",  # Finados
    "2026-11-15",  # Proclamação da República
    "2026-11-20",  # Dia da Consciência Negra (Estadual RJ / Nacional)
    "2026-12-25",  # Natal
}

def classificar_janela_24x7(dt_iso: str) -> tuple:
    """
    Classifica um timestamp ISO no horário de Brasília (BRT):
    Retorna (is_fora_horario, label_motivo)
      is_fora_horario: 0 = Comercial, 1 = Fora do Horário, 2 = Em aberto / Sem data
    """
    if not dt_iso:
        return 2, "Em aberto"

    try:
        dt = datetime.fromisoformat(dt_iso.replace("Z", "+00:00")).astimezone(BRT)
    except Exception:
        return 2, "Data inválida"

    data_str = dt.strftime("%Y-%m-%d")
    hora = dt.time()

    # 1. Fins de semana (Sábado = 5, Domingo = 6)
    if dt.weekday() in (5, 6):
        return 1, "Fim de Semana"

    # 2. Feriados Oficiais RJ
    if data_str in FERIADOS_RJ_2026:
        return 1, "Feriado RJ"

    # 3. Dias úteis comerciais (Segunda a Sexta das 08:00:00 às 17:59:59)
    hora_ini = datetime.strptime("08:00:00", "%H:%M:%S").time()
    hora_fim = datetime.strptime("17:59:59", "%H:%M:%S").time()

    if hora_ini <= hora <= hora_fim:
        return 0, "Horário Comercial"
    else:
        return 1, "Noturno / Madrugada"

# ---------------------------------------------------------------------------
# 3. Cadastro dos 21 Colaboradores da Equipe SNOC (Planilha 17/11/2026)
# ---------------------------------------------------------------------------
CARGOS = ["Analista", "Especialista", "Supervisor", "Governança"]

MEMBERS = [
    {"name": "Ludmilla de Souza", "cargo": 0, "adm": "2025-03-01", "acc": ["712020:5bd6dba2-40a3-46b5-a83f-cf00db09fd8b"]},
    {"name": "Alana Fontes Domingues", "cargo": 0, "adm": "2025-03-01", "acc": ["712020:655fe963-0a05-4ff8-8081-3e0bafc32cdb"]},
    {"name": "Micheline Reche Monteiro de Barros", "cargo": 0, "adm": "2025-03-01", "acc": ["712020:f583790a-8b5f-4c33-9ee6-0834d539fed5"]},
    {"name": "Isaac Magalhaes dos Santos", "cargo": 0, "adm": "2026-04-01", "acc": ["712020:f7fbde81-6bc7-4311-9ce0-7e36ea87bc0f"]},
    {"name": "Matheus Vinicius Seixas De Oliveira", "cargo": 0, "adm": "2025-03-01", "acc": ["712020:dae2d8d3-beeb-4fd5-aa1b-37f28fd677af"]},
    {"name": "Vitor Medeiros Tabelli", "cargo": 0, "adm": "2025-03-01", "acc": ["712020:adf44aaf-bf0f-4489-92e9-deaf9d4c4ff3"]},
    {"name": "Robson Fernandes dos Santos", "cargo": 0, "adm": "2025-03-01", "acc": ["712020:95dbe47c-974e-45e4-8196-e23b9bb381bc"]},
    {"name": "Kevin Guimarães Abrão", "cargo": 0, "adm": "2025-03-01", "acc": ["712020:140a052f-523f-4658-bd2b-4f8e71d27b9d"]},
    {"name": "Kevin Rodrigues dos Santos", "cargo": 0, "adm": "2026-06-01", "acc": ["712020:340e3e9a-011c-4ad6-be1d-6be2853ae88b"]},
    {"name": "Denison Alcantara Sampaio", "cargo": 0, "adm": "2026-04-01", "acc": ["712020:d4659e8f-6477-4162-8180-5ce658703edc"]},
    {"name": "Claudio Simoes", "cargo": 0, "adm": "2025-03-01", "acc": ["712020:b251d16c-6412-4110-8277-b53c362391d5"]},
    {"name": "Catia Selene Gomes Neuman", "cargo": 0, "adm": "2026-04-01", "acc": ["712020:354b19ea-d3ab-46cf-b7ab-89d2e82d093c"]},
    {"name": "Luiz Fernando do Nascimento da Silva", "cargo": 0, "adm": "2025-03-01", "acc": ["712020:783c9ee1-41c1-49eb-a13c-fcf827cff583"]},
    {"name": "Anael Ramon Batista Silva", "cargo": 0, "adm": "2026-08-01", "acc": ["6319fc7655b0a9e29f1c897c", "70121:f9748a51-787e-40f6-bf4b-a011f34c7f65"]},
    {"name": "Aline Perez Ganga", "cargo": 0, "adm": "2026-07-01", "acc": ["712020:60e8d181-77fc-4942-aba8-77448ad13bc2"]},
    {"name": "Guilherme Madeira Massimo", "cargo": 0, "adm": "2026-05-01", "acc": ["712020:f264a2b9-9d56-42b0-9b73-f383ed3727ba"]},
    {"name": "Edson Suraty De Andrade", "cargo": 0, "adm": "2026-09-01", "acc": ["712020:e82aad02-06a8-41b5-ac5f-baa93f16bd4a", "712020:5ed86317-2c80-4b93-bc79-3d39a19ba020"]},
    {"name": "Leonardo Cornelio de Souza", "cargo": 2, "adm": "2025-08-01", "acc": ["712020:80b24cd7-dd46-43c5-9e81-ba99725d53dd"]},
    {"name": "Gelson Henrique Silva Balbino", "cargo": 1, "adm": "2026-05-01", "acc": ["712020:f553e529-a76f-4a57-9300-ce146501edb2"]},
    {"name": "Hagar Cristian Geraldo Vilanova", "cargo": 3, "adm": "2026-06-01", "acc": ["712020:155007e8-ab9d-43f3-9cb5-4a023c7a8ded"]},
    {"name": "Isabelle Martins Gomes", "cargo": 1, "adm": "2025-12-01", "acc": ["712020:dd65b1ce-cc3d-4484-9f88-d48ff50a9cdf", "712020:041459b8-5343-46de-bf97-b31188015a73"]},
]

for m in MEMBERS:
    m["start"] = "2026-01-01" if m["adm"] < "2026-01-01" else m["adm"]

ACCOUNT_TO_PERSON = {}
for idx, m in enumerate(MEMBERS):
    for a in m["acc"]:
        ACCOUNT_TO_PERSON[a] = idx

# ---------------------------------------------------------------------------
# 4. Carregamento da Taxonomia de Regras Determinísticas
# ---------------------------------------------------------------------------
TAXONOMIA_FILE = os.path.join(os.path.dirname(__file__), "taxonomia_regras.json")
REGRAS_TAXONOMIA = []

if os.path.exists(TAXONOMIA_FILE):
    try:
        with open(TAXONOMIA_FILE, "r", encoding="utf-8") as f:
            tax_cfg = json.load(f)
            REGRAS_TAXONOMIA = tax_cfg.get("regras", [])
        print(f"Taxonomia carregada com sucesso: {len(REGRAS_TAXONOMIA)} regras determinísticas.")
    except Exception as e:
        print(f"Aviso: Erro ao carregar {TAXONOMIA_FILE} ({e}). Usando motor padrão.", file=sys.stderr)

MOTIVOS = [
    "Acesso, senha e perfil",
    "Alarmes de monitoração (Spectrum/CheckMK/Zabbix)",
    "Instalação e suporte a software/aplicativos",
    "Sustentação GDIS/OFS (notas, manobras, baldes)",
    "Conectividade e rede do usuário",
    "Hardware e equipamento físico",
    "Infraestrutura física e energia de sites",
    "Atividades internas e treinamentos",
    "Outros / demandas diversas"
]

for r in REGRAS_TAXONOMIA:
    m_name = r["motivo"]
    if m_name not in MOTIVOS:
        MOTIVOS.append(m_name)

def classify_ticket(summary: str, servico: str = "", atividade: str = "") -> tuple:
    """
    Aplica 4 camadas determinísticas:
    1. Regras do JSON (keywords longas primeiro cruzadas com o serviço)
    2. Atividade específica do catálogo (quando não for 'Outros' ou 'Dúvidas')
    3. Heurística padrão de resumo
    4. Fallback 'Outros / demandas diversas'
    Retorna (motive_idx, tier_idx)
    """
    s_lower = (summary or "").lower()
    serv_lower = (servico or "").lower()
    ativ_lower = (atividade or "").lower()

    # Camada 1: Taxonomia JSON
    regras_ordenadas = sorted(
        REGRAS_TAXONOMIA,
        key=lambda x: max((len(k) for k in x.get("condicoes", {}).get("keywords", [""])), default=0),
        reverse=True
    )

    for regra in regras_ordenadas:
        cond = regra.get("condicoes", {})
        serv_match = False
        if not cond.get("servico"):
            serv_match = True
        else:
            serv_match = any(sv.lower() in serv_lower for sv in cond["servico"])

        if serv_match:
            for kw in cond.get("keywords", []):
                kw_l = kw.lower()
                # Para palavras curtas (<=4 letras como dec ou mic), exige palavra isolada
                if len(kw_l) <= 4:
                    if re.search(r'\b' + re.escape(kw_l) + r'\b', s_lower):
                        return MOTIVOS.index(regra["motivo"]), regra.get("tier", 1)
                else:
                    if kw_l in s_lower:
                        return MOTIVOS.index(regra["motivo"]), regra.get("tier", 1)

    # Camada 2: Atividade do Catálogo
    if ativ_lower and ativ_lower not in ["outros", "dúvidas", "duvidas", ""]:
        if any(k in ativ_lower for k in ["acesso", "permiss", "senha"]):
            return 0, 0
        if any(k in ativ_lower for k in ["lentidao", "degradacao", "indisponiv"]):
            return 1, 0
        if any(k in ativ_lower for k in ["instal"]):
            return 2, 1
        if any(k in ativ_lower for k in ["tratamento massivo", "extracao", "carga"]):
            return 3, 1

    # Camada 3: Termos de Resumo
    if any(k in s_lower for k in ["acionamento", "reunião", "treinamento", "validação técnica"]):
        return 7, 2
    if any(k in s_lower for k in ["spectrum", "checkmk", "zabbix", "device has stopped", "alarme"]):
        return 1, 0
    if any(k in s_lower for k in ["link", "dmvpn", "4g", "5g", "vpn", "wifi", "fibra", "queda de conexão"]):
        return 4, 1
    if any(k in s_lower for k in ["senha", "reset", "login", "logon", "token", "desbloque", "acesso"]):
        return 0, 0
    if any(k in s_lower for k in ["gdis", "ofs", "wfm", "balde", "turma presa", "manobra"]):
        return 3, 1
    if any(k in s_lower for k in ["instala", "software", "teams", "office", "sap"]):
        return 2, 1
    if any(k in s_lower for k in ["mouse", "teclado", "monitor", "notebook", "impressora"]):
        return 5, 2
    if any(k in s_lower for k in ["subestação", "nobreak", "gerador"]):
        return 6, 2

    # Camada 4: Fallback
    return MOTIVOS.index("Outros / demandas diversas"), 2

# ---------------------------------------------------------------------------
# 5. Consulta à API Oficial do Jira (/rest/api/3/search/jql)
# ---------------------------------------------------------------------------
def run_jql_search(jql: str, fields: list, expand_changelog: bool = False):
    """
    Executa busca paginada na rota oficial /rest/api/3/search/jql usando nextPageToken.
    """
    url = f"{JIRA_BASE_URL}/rest/api/3/search/jql"
    all_issues = []
    next_page_token = None

    print(f"Executando JQL no Jira Cloud:\n{jql}\n")

    while True:
        payload = {
            "jql": jql,
            "maxResults": 100,
            "fields": fields
        }
        if expand_changelog:
            payload["expand"] = "changelog"
        if next_page_token:
            payload["nextPageToken"] = next_page_token

        res = requests.post(url, auth=AUTH, headers=HEADERS, json=payload, timeout=90)

        if res.status_code != 200:
            print(f"ERRO FATAL da API Jira (Status {res.status_code}): {res.text}", file=sys.stderr)
            sys.exit(1)

        data = res.json()
        issues = data.get("issues", [])
        if not issues:
            break

        all_issues.extend(issues)
        print(f"  Coletados {len(all_issues)} chamados...")

        next_page_token = data.get("nextPageToken")
        if not next_page_token or data.get("isLast", False):
            break

    return all_issues

def fetch_data():
    """
    Monta a JQL consolidada das filas de Sistemas, Transformação Digital
    e colaboradores do SNOC conforme a data de admissão.
    """
    snoc_clauses = [
        '(assignee in ("712020:655fe963-0a05-4ff8-8081-3e0bafc32cdb", "712020:041459b8-5343-46de-bf97-b31188015a73", "712020:80b24cd7-dd46-43c5-9e81-ba99725d53dd", "712020:5bd6dba2-40a3-46b5-a83f-cf00db09fd8b", "712020:b251d16c-6412-4110-8277-b53c362391d5", "712020:140a052f-523f-4658-bd2b-4f8e71d27b9d", "712020:783c9ee1-41c1-49eb-a13c-fcf827cff583", "712020:dae2d8d3-beeb-4fd5-aa1b-37f28fd677af", "712020:f583790a-8b5f-4c33-9ee6-0834d539fed5", "712020:95dbe47c-974e-45e4-8196-e23b9bb381bc", "712020:adf44aaf-bf0f-4489-92e9-deaf9d4c4ff3") AND created >= "2026-01-01")',
        '(assignee in ("712020:354b19ea-d3ab-46cf-b7ab-89d2e82d093c", "712020:d4659e8f-6477-4162-8180-5ce658703edc", "712020:f7fbde81-6bc7-4311-9ce0-7e36ea87bc0f") AND created >= "2026-04-01")',
        '(assignee in ("712020:f553e529-a76f-4a57-9300-ce146501edb2", "712020:f264a2b9-9d56-42b0-9b73-f383ed3727ba") AND created >= "2026-05-01")',
        '(assignee in ("712020:155007e8-ab9d-43f3-9cb5-4a023c7a8ded", "712020:340e3e9a-011c-4ad6-be1d-6be2853ae88b") AND created >= "2026-06-01")',
        '(assignee in ("712020:60e8d181-77fc-4942-aba8-77448ad13bc2") AND created >= "2026-07-01")',
        '(assignee in ("6319fc7655b0a9e29f1c897c", "70121:f9748a51-787e-40f6-bf4b-a011f34c7f65") AND created >= "2026-08-01")',
        '(assignee in ("712020:5ed86317-2c80-4b93-bc79-3d39a19ba020", "712020:e82aad02-06a8-41b5-ac5f-baa93f16bd4a") AND created >= "2026-09-01")'
    ]
    snoc_or = " OR ".join(snoc_clauses)

    consolidated_jql = (
        'created >= "2026-01-01" '
        'AND priority in ("Baixa", "Média", "Low", "Medium") '
        'AND ('
        '  "Fila Equipe" in aqlFunction("objectType = Equipe AND CoordenacaoTI.Key IN (EI-86184, EI-86185, EI-86182, EI-25793)") '
        f'  OR {snoc_or}'
        ') ORDER BY created DESC'
    )

    fields = [
        "key", "summary", "issuetype", "priority", "status",
        "created", "resolutiondate", "customfield_12014", "assignee",
        "customfield_12010", "customfield_12012"
    ]

    issues = run_jql_search(consolidated_jql, fields, expand_changelog=True)

    issue_dict = {}
    passagens_list = []  # Lista de eventos para a contagem de Atendimentos

    print("\nProcessando chamados e mapeando histórico de passagens...")
    for it in issues:
        k = it["key"]
        issue_dict[k] = it
        f = it.get("fields", {})

        c_raw = f.get("created", "")
        r_raw = f.get("resolutiondate", "")
        q_name = f.get("customfield_12014") or "(Sem Fila Equipe)"
        ass = f.get("assignee") or {}
        ass_id = ass.get("accountId")

        # Passagem final
        horario_final = r_raw if r_raw else c_raw
        if ass_id and ass_id in ACCOUNT_TO_PERSON:
            p_idx = ACCOUNT_TO_PERSON[ass_id]
            if c_raw[:10] >= MEMBERS[p_idx]["start"]:
                passagens_list.append((k, p_idx, q_name, horario_final))
        else:
            passagens_list.append((k, -1, q_name, horario_final))

        # Passagens intermediárias via changelog
        histories = it.get("changelog", {}).get("histories", [])
        for h in histories:
            h_created = h.get("created", "")
            for item in h.get("items", []):
                if item.get("field") in ["assignee", "Fila Equipe"]:
                    to_acc = item.get("to")
                    to_str = item.get("toString") or q_name
                    if to_acc and to_acc in ACCOUNT_TO_PERSON:
                        p_idx = ACCOUNT_TO_PERSON[to_acc]
                        if c_raw[:10] >= MEMBERS[p_idx]["start"]:
                            passagens_list.append((k, p_idx, to_str, h_created))

    return issue_dict, passagens_list

# ---------------------------------------------------------------------------
# 6. Montagem do Payload Compacto (DATA)
# ---------------------------------------------------------------------------
def build_payload(issue_dict, passagens_list):
    prj_list = []
    q_list = ["SNOC", "(Sem Fila Equipe)"]
    t_list = []
    st_list = []
    type_ids = {}

    rows = []
    key_to_row_idx = {}

    sorted_keys = sorted(issue_dict.keys(), reverse=True)

    for k in sorted_keys:
        it = issue_dict[k]
        f = it.get("fields", {})

        parts = k.split("-")
        prj = parts[0]
        num = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0

        if prj not in prj_list:
            prj_list.append(prj)
        prj_idx = prj_list.index(prj)

        summary = f.get("summary", "")

        t_obj = f.get("issuetype") or {}
        t_name = t_obj.get("name", "Outros")
        t_id = t_obj.get("id")
        if t_name not in t_list:
            t_list.append(t_name)
        t_idx = t_list.index(t_name)
        if t_id:
            type_ids.setdefault(t_name, []).append(t_id)

        q_name = f.get("customfield_12014") or "(Sem Fila Equipe)"
        if q_name not in q_list:
            q_list.append(q_name)
        q_idx = q_list.index(q_name)

        st_name = (f.get("status") or {}).get("name", "Aberto")
        if st_name not in st_list:
            st_list.append(st_name)
        st_idx = st_list.index(st_name)

        # Campos do Catálogo de Serviços
        servico = f.get("customfield_12010") or ""
        atividade = f.get("customfield_12012") or ""

        m_idx, tier_idx = classify_ticket(summary, servico, atividade)
        if "SNOC" in (q_name or "").upper():
            tier_idx = 3  # Fila SNOC

        c_raw = f.get("created", "")
        c_month = int(c_raw[5:7]) if len(c_raw) >= 7 else 1
        c_int = int(c_raw[:10].replace("-", "")) if len(c_raw) >= 10 else 20260101

        r_raw = f.get("resolutiondate")
        if r_raw:
            r_month = int(r_raw[5:7])
            r_int = int(r_raw[:10].replace("-", ""))
            is_done = 1
            ts_ref = r_raw
        else:
            r_month = 13
            r_int = 0
            is_done = 0
            ts_ref = ""

        # Classificação Janela 24x7
        is_fora_horario, janela_label = classificar_janela_24x7(ts_ref)

        # Mapeamento de Área da Custódia Final: 0=Sistemas, 1=Transformação Digital, 2=SNOC
        ass = f.get("assignee") or {}
        ass_id = ass.get("accountId")
        if "SNOC" in q_name.upper() and ass_id in ACCOUNT_TO_PERSON:
            area_idx = 2
        elif any(sigla in q_name.upper() for sigla in ["GDIS", "SPI", "AGV", "LIA", "URA", "LIGHT+", "TELEMETRIA", "GIS"]):
            area_idx = 1
        else:
            area_idx = 0

        # Registro compacto do chamado
        row = [
            prj_idx, num, summary, t_idx, q_idx, st_idx,
            m_idx, tier_idx, c_month, r_month, c_int, r_int,
            is_done, is_fora_horario, area_idx
        ]
        key_to_row_idx[k] = len(rows)
        rows.append(row)

    # Serialização do array linear de Atendimentos (passagens)
    pairs = []
    for k, p_idx, q_str, ts_pass in passagens_list:
        if k in key_to_row_idx:
            r_idx = key_to_row_idx[k]
            fora_pass, _ = classificar_janela_24x7(ts_pass)
            pairs.extend([r_idx, p_idx, fora_pass])

    now_brt = datetime.now(BRT)
    extract_str = now_brt.strftime("%d/%m/%Y")

    payload = {
        "cargo": CARGOS,
        "pc": [m["cargo"] for m in MEMBERS],
        "adm": [m["adm"] for m in MEMBERS],
        "start": [m["start"] for m in MEMBERS],
        "prj": prj_list,
        "q": q_list,
        "t": t_list,
        "st": st_list,
        "m": MOTIVOS,
        "tier": ["Quick Wins", "Médio Prazo", "Manter Especialistas", "Fila SNOC"],
        "p": [m["name"] for m in MEMBERS],
        "acc": [m["acc"] for m in MEMBERS],
        "typeIds": {k: list(set(v)) for k, v in type_ids.items()},
        "rows": rows,
        "pairs": pairs,
        "extract": extract_str
    }
    return payload

# ---------------------------------------------------------------------------
# 7. Injeção no HTML e Publicação
# ---------------------------------------------------------------------------
def generate_html(payload, template_path="template/index_template.html", output_path="public/index.html"):
    if not os.path.exists(template_path):
        print(f"ERRO: Template não encontrado em '{template_path}'.", file=sys.stderr)
        sys.exit(1)

    with open(template_path, "r", encoding="utf-8") as f:
        content = f.read()

    data_json = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
    new_data_str = f"const DATA = {data_json};"

    # Substituição estável baseada em marcadores (segura para arquivos grandes)
    start_marker = "const DATA = {"
    end_marker = "const R = DATA.rows"

    idx_start = content.find(start_marker)
    idx_end = content.find(end_marker)

    if idx_start != -1 and idx_end != -1:
        semicolon_idx = content.rfind(";", idx_start, idx_end)
        if semicolon_idx != -1:
            new_content = content[:idx_start] + new_data_str + content[semicolon_idx+1:]
        else:
            new_content = content[:idx_start] + new_data_str + "\n" + content[idx_end:]
    elif "__DATA_JSON__" in content:
        new_content = content.replace("__DATA_JSON__", new_data_str)
    else:
        print("ERRO: Marcador 'const DATA = {' não encontrado no template.", file=sys.stderr)
        sys.exit(1)

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(new_content)

    print("\n==================================================")
    print("Sucesso! Painel gerado com dados atualizados do Jira.")
    print(f"Total de chamados únicos consolidados: {len(payload['rows'])}")
    print(f"Total de passagens (atendimentos): {len(payload['pairs']) // 3}")
    print(f"Data de referência da extração: {payload['extract']}")
    print("==================================================\n")

def main():
    issue_dict, passagens_list = fetch_data()
    payload = build_payload(issue_dict, passagens_list)
    generate_html(payload)

if __name__ == "__main__":
    main()
