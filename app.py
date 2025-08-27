# Senado Monitor — MVP (v2 com session_state + forms)
# pip install streamlit requests xmltodict pandas
import json
from pathlib import Path
from typing import Dict, List, Optional, Any

import requests
import xmltodict
import pandas as pd
import streamlit as st

BASE = "https://legis.senado.leg.br/dadosabertos"
WATCHFILE = Path("watchlist.json")

# ---------------- Util ----------------
def _clean_text(x: Optional[str]) -> str:
    if x is None:
        return ""
    if isinstance(x, (int, float)):
        return str(x)
    return str(x).strip()

def _get(url: str, params: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    try:
        r = requests.get(url, params=params, timeout=30)
        r.raise_for_status()
        return xmltodict.parse(r.text)
    except Exception as e:
        st.error(f"Erro ao acessar {url}: {e}")
        return None

# ------------- Camada de dados (API) -------------
def pesquisar_materias(sigla: Optional[str] = None,
                       ano: Optional[int] = None,
                       palavra_chave: Optional[str] = None,
                       codigo_situacao: Optional[str] = None,
                       tramitando: Optional[bool] = None,
                       indicador_situacao_atual: Optional[str] = None) -> pd.DataFrame:
    url = f"{BASE}/materia/pesquisa/lista"
    params: Dict[str, Any] = {}
    if sigla: params["sigla"] = sigla
    if ano: params["ano"] = int(ano)
    if palavra_chave: params["palavraChave"] = palavra_chave
    if codigo_situacao: params["codigoSituacao"] = codigo_situacao
    if tramitando is not None: params["tramitando"] = "S" if tramitando else "N"
    if indicador_situacao_atual: params["indicadorSituacaoAtual"] = indicador_situacao_atual

    doc = _get(url, params)
    if not doc:
        return pd.DataFrame()

    raiz = doc.get("PesquisaBasicaMateria") or doc.get("PesquisaBasicaMateriav7") or doc
    materias = (((raiz or {}).get("Materias") or {}).get("Materia"))
    if materias is None:
        return pd.DataFrame()
    if isinstance(materias, dict):
        materias = [materias]

    rows = []
    for m in materias:
        rows.append({
            "codigo": _clean_text(m.get("Codigo")),
            "sigla": _clean_text(m.get("Sigla")),
            "numero": _clean_text(m.get("Numero")),
            "ano": _clean_text(m.get("Ano")),
            "ementa": _clean_text(m.get("Ementa")),
            "autor": _clean_text(m.get("Autor")),
            "situacao": _clean_text(((m.get("SituacaoAtual") or {}).get("DescricaoSituacao"))),
            "link_tramitacao": _clean_text(((m.get("LinkProcesso") or m.get("UrlTramitacao") or ""))),
        })
    df = pd.DataFrame(rows)
    return df.reindex(columns=["codigo","sigla","numero","ano","ementa","autor","situacao","link_tramitacao"])

def situacao_atual(codigo: str) -> Dict[str, Any]:
    url = f"{BASE}/materia/situacaoatual/{codigo}"
    doc = _get(url)
    if not doc:
        return {}
    raiz = doc.get("SituacaoAtualMateria") or doc
    materia = (raiz.get("Materia") or {})
    sit = (raiz.get("SituacaoAtual") or {})
    return {
        "codigo": _clean_text(materia.get("Codigo")) or _clean_text(codigo),
        "descricao": _clean_text(sit.get("DescricaoSituacao")),
        "data": _clean_text(sit.get("DataSituacao")),
        "orgao": _clean_text(sit.get("DescricaoOrgao")),
    }

def materias_atualizadas() -> pd.DataFrame:
    url = f"{BASE}/materia/atualizadas"
    doc = _get(url)
    if not doc:
        return pd.DataFrame()
    raiz = doc.get("AtualizacoesMateria") or doc
    itens = ((raiz.get("Materias") or {}).get("Materia"))
    if itens is None:
        return pd.DataFrame()
    if isinstance(itens, dict):
        itens = [itens]
    rows = []
    for m in itens:
        rows.append({
            "codigo": _clean_text(m.get("Codigo")),
            "sigla": _clean_text(m.get("Sigla")),
            "numero": _clean_text(m.get("Numero")),
            "ano": _clean_text(m.get("Ano")),
            "ultima_atualizacao": _clean_text(m.get("DataUltimaAtualizacao") or m.get("DataAtualizacao")),
            "ementa": _clean_text(m.get("Ementa")),
        })
    return pd.DataFrame(rows)

# ------------- Persistência (carteira) -------------
def load_watchlist() -> Dict[str, Any]:
    if WATCHFILE.exists():
        try:
            return json.loads(WATCHFILE.read_text(encoding="utf-8"))
        except Exception:
            return {"itens": {}, "historico": []}
    return {"itens": {}, "historico": []}

def save_watchlist(data: Dict[str, Any]) -> None:
    WATCHFILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def add_to_watchlist(item: Dict[str, Any]):
    db = load_watchlist()
    codigo = item.get("codigo")
    if not codigo:
        return
    db["itens"][codigo] = item
    save_watchlist(db)

def remove_from_watchlist(codigos: List[str]):
    db = load_watchlist()
    for c in codigos:
        db["itens"].pop(c, None)
    save_watchlist(db)

def check_updates() -> pd.DataFrame:
    db = load_watchlist()
    itens = db.get("itens", {})
    changes = []
    for codigo, meta in itens.items():
        s = situacao_atual(codigo)
        nova = s.get("descricao")
        antiga = meta.get("situacao")
        if nova and nova != antiga:
            changes.append({
                "codigo": codigo,
                "antes": antiga,
                "depois": nova,
                "data": s.get("data"),
                "orgao": s.get("orgao"),
            })
            meta["situacao"] = nova
            itens[codigo] = meta
    if changes:
        hist = db.get("historico", [])
        hist.extend(changes)
        db["historico"] = hist
        db["itens"] = itens
        save_watchlist(db)
    return pd.DataFrame(changes)

# ------------- APP -------------
st.set_page_config(page_title="Senado Monitor — MVP", page_icon="🏛️", layout="wide")
st.title("🏛️ Senado Monitor — MVP")
st.markdown("""
**Objetivo:** pesquisar matérias legislativas diretamente nos webservices do Senado e criar uma **carteira de acompanhamento**.

*Dica:* preencha 1–2 filtros primeiro (por ex., **sigla** e **ano**). A busca por palavra-chave depende do parâmetro `palavraChave`.
""")

# Estado persistente
if "results_df" not in st.session_state:
    st.session_state.results_df = pd.DataFrame()
if "selected_codes" not in st.session_state:
    st.session_state.selected_codes = []

# -------- Lateral: formulário de pesquisa --------
with st.sidebar:
    st.header("Filtros de Pesquisa")
    with st.form("search_form", clear_on_submit=False):
        col1, col2 = st.columns(2)
        with col1:
            sigla = st.text_input("Sigla", value="PL").strip().upper()
        with col2:
            ano = st.number_input("Ano", min_value=1988, max_value=2100, value=2025, step=1)
        palavra = st.text_input("Palavra-chave (ementa/assunto)", value="")
        c1, c2 = st.columns(2)
        with c1:
            tramitando = st.checkbox("Somente tramitando", value=True)
        with c2:
            indicador_atual = st.selectbox("Situação atual?", options=["(vazio)", "S", "N"], index=1)
            indicador_atual = None if indicador_atual == "(vazio)" else indicador_atual
        codigo_situacao = st.text_input("Código de Situação (opcional)", value="")
        submit_search = st.form_submit_button("🔎 Executar pesquisa")

    if submit_search:
        with st.spinner("Consultando webservice do Senado..."):
            st.session_state.results_df = pesquisar_materias(
                sigla=sigla or None,
                ano=int(ano) if ano else None,
                palavra_chave=palavra or None,
                codigo_situacao=codigo_situacao or None,
                tramitando=tramitando,
                indicador_situacao_atual=indicador_atual,
            )
        if st.session_state.results_df.empty:
            st.warning("Nenhum resultado encontrado (ou erro na consulta). Ajuste os filtros e tente novamente.")
        else:
            st.success("Resultados atualizados.")

# -------- Área principal: resultados persistidos --------
df = st.session_state.results_df
st.subheader("Resultados")
if df.empty:
    st.info("Execute uma pesquisa para ver resultados.")
else:
    st.dataframe(df, use_container_width=True)

    # Formulário para adicionar à carteira (evita rerun ao selecionar)
    st.markdown("### Adicionar à carteira")
    with st.form("add_form", clear_on_submit=True):
        options = list(df["codigo"])
        selected = st.multiselect("Escolha os CÓDIGOS a acompanhar", options=options, default=[])
        add_btn = st.form_submit_button("➕ Adicionar selecionados")
        if add_btn and selected:
            for c in selected:
                linha = df[df["codigo"] == c].iloc[0].to_dict()
                add_to_watchlist(linha)
            st.success(f"Adicionados {len(selected)} à carteira.")

# -------- Carteira --------
st.divider()
st.header("📌 Carteira de Acompanhamento")
_db = load_watchlist()
carteira = pd.DataFrame(_db.get("itens", {})).T.reset_index(drop=True)
if carteira.empty:
    st.info("Sua carteira está vazia. Faça uma pesquisa e adicione matérias.")
else:
    st.dataframe(carteira[["codigo","sigla","numero","ano","ementa","situacao"]], use_container_width=True)
    with st.form("remove_form", clear_on_submit=True):
        rems = st.multiselect("Remover da carteira (selecione códigos)", options=list(carteira["codigo"]))
        rem_btn = st.form_submit_button("🗑️ Remover selecionados")
        if rem_btn and rems:
            remove_from_watchlist(rems)
            st.success(f"Removidos {len(rems)} itens. Recarregue para ver a lista atualizada.")
    if st.button("🔔 Verificar mudanças agora"):
        with st.spinner("Checando situação atual das matérias da carteira..."):
            mud = check_updates()
        if mud.empty:
            st.info("Nenhuma mudança detectada agora.")
        else:
            st.success("Mudanças detectadas!")
            st.dataframe(mud, use_container_width=True)

# -------- Atualizadas recentemente --------
st.divider()
st.header("🕒 Atualizadas recentemente (janela de referência)")
with st.spinner("Carregando últimas atualizações públicas..."):
    atual = materias_atualizadas()
if atual.empty:
    st.write("Sem dados de atualizações no momento.")
else:
    st.dataframe(atual, use_container_width=True)

st.caption("Fonte: Webservices de Dados Abertos do Senado Federal — rota base legis.senado.leg.br/dadosabertos")
