import csv
import io
import re
import unicodedata
from datetime import date, datetime, timedelta

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st


st.set_page_config(
    page_title="Análise de Incidentes",
    page_icon="📊",
    layout="wide",
)

RECOGNIZED_HEADERS = {
    "inc", "incidente", "impacto", "designado", "grupo designado", "relacionado",
    "inc infra", "inc infraestrutura", "site", "tipo de site", "falha",
    "falha informacao", "acao", "uf", "estado", "infraestrutura", "corrigidos",
    "total impactos", "total", "dia", "data", "date", "data incidente",
    "data do incidente", "data abertura", "data de abertura", "data impacto",
    "data do impacto",
}
DATE_HEADERS = {
    "dia", "date", "data", "data incidente", "data do incidente", "data abertura",
    "data de abertura", "data impacto", "data do impacto", "abertura", "fechamento",
    "criacao", "resolucao", "created at", "updated at",
}
DATE_HEADER_PATTERN = re.compile(
    r"^data (do |de )?(incidente|impacto|abertura|fechamento|criacao|resolucao|acao|registro)$"
)
UF_PATTERN = re.compile(
    r"^\s*(AC|AL|AP|AM|BA|CE|DF|ES|GO|MA|MT|MS|MG|PA|PB|PR|PE|PI|RJ|RN|RS|RO|RR|SC|SP|SE|TO)(?=$|[^A-Z])",
    re.IGNORECASE,
)
PALETTE = ["#d92d2d", "#08b8c5", "#f39c12", "#d946ef", "#16a34a", "#8b5cf6", "#2563eb", "#f97316"]
IMPACT_COLOR = "#d92d2d"
INFRASTRUCTURE_COLOR = "#2563eb"


def normalize_header(value):
    text = unicodedata.normalize("NFD", str(value or ""))
    text = "".join(character for character in text if unicodedata.category(character) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def is_date_header(header):
    return header in DATE_HEADERS or bool(DATE_HEADER_PATTERN.fullmatch(header))


def read_matrix(uploaded_file):
    content = uploaded_file.getvalue()
    if uploaded_file.name.lower().endswith(".csv"):
        sample = content[:8192].decode("utf-8-sig", errors="replace")
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=";,\t").delimiter
        except csv.Error:
            delimiter = ";" if sample.count(";") > sample.count(",") else ","
        try:
            return pd.read_csv(
                io.BytesIO(content), header=None, dtype=object, sep=delimiter,
                encoding="utf-8-sig", keep_default_na=False,
            ).values.tolist()
        except UnicodeDecodeError:
            return pd.read_csv(
                io.BytesIO(content), header=None, dtype=object, sep=delimiter,
                encoding="latin-1", keep_default_na=False,
            ).values.tolist()
    return pd.read_excel(io.BytesIO(content), header=None, dtype=object).values.tolist()


def matrix_to_records(matrix):
    header_index = -1
    highest_score = 0
    for index, row in enumerate(matrix[:30]):
        score = sum(normalize_header(value) in RECOGNIZED_HEADERS for value in row)
        if score > highest_score:
            header_index, highest_score = index, score
    if header_index < 0 or highest_score < 2:
        raise ValueError(
            "Não encontrei um cabeçalho reconhecido. Verifique as colunas da planilha "
            "(por exemplo INC, IMPACTO, INC. INFRA., UF, SITE ou TIPO DE SITE)."
        )

    headers = [normalize_header(value) for value in matrix[header_index]]
    records = []
    for row in matrix[header_index + 1:]:
        source = {
            header: row[index] if index < len(row) else ""
            for index, header in enumerate(headers)
            if header
        }
        if any(str(value).strip() for value in source.values()):
            records.append(source)
    return records


def value_for(fields, *keys):
    for key in keys:
        value = fields.get(key, "")
        if value is not None and str(value).strip() != "":
            return value
    return ""


def parse_number(value):
    text = re.sub(r"[^0-9,.-]", "", str(value or "0")).strip()
    if not text:
        return 0.0
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    elif text.count(".") > 1:
        parts = text.split(".")
        text = "".join(parts[:-1]) + "." + parts[-1]
    try:
        return float(text)
    except ValueError:
        return 0.0


def parse_date(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, (datetime, date, pd.Timestamp)):
        return value.date() if isinstance(value, (datetime, pd.Timestamp)) else value
    if isinstance(value, (int, float)) and 20000 <= value <= 80000:
        return (datetime(1899, 12, 30) + timedelta(days=float(value))).date()

    text = str(value).strip()
    if not text:
        return None
    if re.fullmatch(r"\d{5}(\.\d+)?", text):
        serial = float(text)
        if 20000 <= serial <= 80000:
            return (datetime(1899, 12, 30) + timedelta(days=serial)).date()
    brazilian = re.match(r"^(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})", text)
    if brazilian:
        day, month, year = map(int, brazilian.groups())
        year = year + 2000 if year < 100 else year
        try:
            return date(year, month, day)
        except ValueError:
            return None
    iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", text)
    if iso:
        try:
            return date(*map(int, iso.groups()))
        except ValueError:
            return None
    return None


def parse_day(value):
    text = str(value or "").strip()
    if re.fullmatch(r"\d{1,2}", text) and 1 <= int(text) <= 31:
        return int(text)
    return None


def normalize_record(fields):
    date_field = next((name for name in fields if is_date_header(name)), "")
    parsed_date = parse_date(fields.get(date_field)) if date_field else None
    day_only = parse_day(fields.get(date_field)) if date_field == "dia" and not parsed_date else None

    site = str(value_for(fields, "site") or "").strip()
    infra_id = str(value_for(
        fields, "inc infra", "inc infraestrutura", "incidente infra",
        "incidente infraestrutura", "infra", "infraestrutura",
        "incidentes infraestrutura",
    ) or value_for(fields, "incidente", "inc")).strip()
    detailed = any(name in fields for name in (
        "inc", "impacto", "incidente", "tipo de site", "falha", "falha informacao"
    ))

    if detailed:
        uf = str(value_for(fields, "uf", "estado") or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{2}", uf):
            match = UF_PATTERN.match(site)
            uf = match.group(1).upper() if match else ""
        if not uf:
            return None
        impact_description = str(value_for(fields, "impacto") or "").strip()
        impact_type = str(
            impact_description or value_for(fields, "falha informacao", "falha", "tipo impacto") or "Não informado"
        ).strip()
        if normalize_header(impact_type) == "falha massiva soo":
            impact_type = "FALHA MASSIVA-SOOS"
        action = normalize_header(value_for(fields, "acao", "status", "situacao"))
        resolved = bool(re.search(
            r"\b(corrigido|corrigida|resolvido|resolvida|concluido|concluida|encerrado|encerrada|restabelecido|restabelecida|regularizado|regularizada)\b",
            action,
        )) and not bool(re.search(r"\bnao\s+(corrigido|corrigida|resolvido|resolvida|concluido|concluida|encerrado|encerrada)\b", action))
        record = {
            "uf": uf,
            "impactos": 1 if impact_description else 0,
            "infraestrutura": 1 if infra_id else 0,
            "corrigidos": 1 if resolved else 0,
            "incident_id": str(value_for(fields, "incidente", "inc") or "").strip() or None,
            "infra_id": infra_id or None,
            "tipo_site": str(value_for(fields, "tipo de site", "tipo site", "site type") or "N/C").strip(),
            "tipo_impacto": impact_type,
            "detailed": True,
        }
    else:
        uf = str(value_for(fields, "uf", "estado") or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{2}", uf):
            return None
        record = {
            "uf": uf,
            "impactos": parse_number(value_for(fields, "impactos", "impactos total", "total impactos", "total")),
            "infraestrutura": parse_number(value_for(fields, "infraestrutura", "incidentes infraestrutura", "total infraestrutura")),
            "corrigidos": parse_number(value_for(fields, "corrigidos", "incidentes corrigidos", "total corrigidos")),
            "incident_id": None,
            "infra_id": None,
            "tipo_site": str(value_for(fields, "tipo site", "site type", "tipo de site", "site") or "N/C").strip(),
            "tipo_impacto": str(value_for(fields, "tipo impacto", "impact type", "impacto", "tipo") or "Não informado").strip(),
            "detailed": False,
        }

    record.update({"source": fields, "data": parsed_date, "dia": day_only})
    return record


def count_infrastructure(records):
    unique_ids = {record["infra_id"] for record in records if record["detailed"] and record["infra_id"]}
    aggregate = sum(record["infraestrutura"] for record in records if not record["detailed"])
    return len(unique_ids) + aggregate


def count_corrected(records):
    unique_ids = {
        record["infra_id"] for record in records
        if record["detailed"] and record["corrigidos"] and record["infra_id"]
    }
    aggregate = sum(record["corrigidos"] for record in records if not record["detailed"])
    return len(unique_ids) + aggregate


def count_unique_incidents(records, identifier):
    identifiers = {record[identifier] for record in records if record["detailed"] and record[identifier]}
    fallback = sum(
        record["impactos"] for record in records
        if not (record["detailed"] and record[identifier])
    )
    return len(identifiers) + fallback


def group_count(records, key):
    result = {}
    for record in records:
        result[record[key]] = result.get(record[key], 0) + record["impactos"]
    return result


def metric_by(records, key, metric):
    groups = {}
    for record in records:
        groups.setdefault(record[key], []).append(record)
    return {name: metric(group) for name, group in groups.items()}


def build_bar_chart(labels, values, horizontal=False):
    colors = [PALETTE[index % len(PALETTE)] for index in range(len(values))]
    if values:
        maximum = max(values)
        colors = [IMPACT_COLOR if value == maximum and maximum > 0 else colors[index] for index, value in enumerate(values)]
    figure = go.Figure(go.Bar(
        x=values if horizontal else labels,
        y=labels if horizontal else values,
        orientation="h" if horizontal else "v",
        marker={"color": colors, "line": {"color": colors, "width": 2}},
        text=values,
        textposition="outside",
        hovertemplate="%{y}: %{x}<extra></extra>" if horizontal else "%{x}: %{y}<extra></extra>",
    ))
    figure.update_layout(
        height=340,
        margin={"l": 12, "r": 24, "t": 18, "b": 36},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"color": "#444", "family": "Inter, sans-serif"},
        showlegend=False,
        xaxis={"showgrid": False, "zeroline": False} if not horizontal else {"showgrid": True, "gridcolor": "#e5e5e5", "zeroline": False},
        yaxis={"showgrid": True, "gridcolor": "#e5e5e5", "zeroline": False} if not horizontal else {"showgrid": False, "zeroline": False},
    )
    return figure


def build_donut(labels, values):
    figure = go.Figure(go.Pie(
        labels=labels,
        values=values,
        hole=0.58,
        marker={"colors": [PALETTE[index % len(PALETTE)] for index in range(len(values))],
                "line": {"color": "#fff", "width": 3}},
        textinfo="percent",
        hovertemplate="%{label}: %{value} (%{percent})<extra></extra>",
    ))
    figure.update_layout(
        height=340,
        margin={"l": 8, "r": 8, "t": 8, "b": 8},
        paper_bgcolor="rgba(0,0,0,0)",
        font={"color": "#444", "family": "Inter, sans-serif"},
        legend={"orientation": "v", "x": 1, "y": 0.5},
    )
    return figure


def top_summary(label, values, limit=3):
    entries = sorted(values.items(), key=lambda item: (-item[1], str(item[0])))[:limit]
    if not entries:
        return f"{label}: sem dados."
    return f"{label}: " + " | ".join(f"{name}: {value:g}" for name, value in entries) + "."


def clear_upload():
    st.session_state.pop("upload", None)
    st.session_state.pop("records", None)
    st.session_state.pop("table_image", None)


def main():
    st.title("Análise de Incidentes de Impactos")
    st.caption("Importe sua planilha para explorar impactos, infraestrutura e incidentes.")
    upload_col, clear_col = st.columns([1, 1])
    with upload_col:
        uploaded_file = st.file_uploader(
            "Importar Excel / CSV", type=["csv", "xlsx", "xls"], key="upload"
        )
    with clear_col:
        st.button("Limpar importação", on_click=clear_upload)

    if uploaded_file is not None:
        try:
            matrix = read_matrix(uploaded_file)
            imported = [
                normalized for normalized in (normalize_record(row) for row in matrix_to_records(matrix))
                if normalized is not None
            ]
            if not imported:
                st.error("Não encontrei linhas válidas com UF. Confira o cabeçalho e os dados da planilha.")
                return
            st.session_state["records"] = imported
        except (ValueError, ImportError, OSError, pd.errors.ParserError) as error:
            st.error(f"Não foi possível importar o arquivo: {error}")
            return
        except Exception as error:
            st.error(f"Erro ao ler a planilha: {error}")
            return

    records = st.session_state.get("records", [])
    if not records:
        st.info("Importe uma planilha Excel ou CSV para iniciar a análise.")
        return

    source_keys = {key for record in records for key in record["source"]}
    date_field = next(
        (key for key in ["dia", "data incidente", "data do incidente", "data abertura",
                         "data de abertura", "data impacto", "data do impacto", "data", "date", "created at"]
         if key in source_keys),
        next((key for key in source_keys if is_date_header(key)), ""),
    )

    with st.expander("Filtros de análise", expanded=True):
        filter_cols = st.columns(5)
        uf = filter_cols[0].selectbox("UF", ["Todas"] + sorted({r["uf"] for r in records}))
        site = filter_cols[1].selectbox("Tipo de site", ["Todos"] + sorted({r["tipo_site"] for r in records}))
        impact_type = filter_cols[2].selectbox("Tipo de impacto", ["Todos"] + sorted({r["tipo_impacto"] for r in records}))
        date_from = date_to = None
        if date_field:
            date_from = filter_cols[3].date_input("Data inicial", value=None)
            date_to = filter_cols[4].date_input("Data final", value=None)
            st.caption(f"Análise por período usando a coluna “{date_field.upper()}”.")
        else:
            st.caption("A planilha não contém uma coluna de data reconhecida; o filtro por período está indisponível.")

    if date_from and date_to and date_from > date_to:
        st.warning("A data inicial deve ser anterior ou igual à data final.")
        return

    filtered = []
    for record in records:
        if uf != "Todas" and record["uf"] != uf:
            continue
        if site != "Todos" and record["tipo_site"] != site:
            continue
        if impact_type != "Todos" and record["tipo_impacto"] != impact_type:
            continue
        if date_from or date_to:
            if record["data"]:
                if date_from and record["data"] < date_from:
                    continue
                if date_to and record["data"] > date_to:
                    continue
            elif record["dia"] and date_from and date_to:
                month = date(date_from.year, date_from.month, 1)
                occurs = False
                while month <= date_to:
                    try:
                        candidate = date(month.year, month.month, record["dia"])
                        occurs = occurs or date_from <= candidate <= date_to
                    except ValueError:
                        pass
                    month = date(month.year + (month.month == 12), month.month % 12 + 1, 1)
                if not occurs:
                    continue
            else:
                continue
        filtered.append(record)

    impacts_total = sum(record["impactos"] for record in filtered)
    infra_total = count_infrastructure(filtered)
    corrected_total = count_corrected(filtered)
    metrics = st.columns(4)
    metrics[0].metric("Total de impactos", f"{impacts_total:g}")
    metrics[1].metric("Incidentes infraestrutura", f"{infra_total:g}")
    metrics[2].metric("Incidentes corrigidos", f"{corrected_total:g}")
    metrics[3].metric("Hoje", date.today().strftime("%d/%m/%Y"))

    impacts_by_uf = group_count(filtered, "uf")
    impacts_by_site = group_count(filtered, "tipo_site")
    infra_by_uf = metric_by(filtered, "uf", count_infrastructure)
    impacts_by_type = metric_by(
        filtered, "tipo_impacto",
        lambda group: count_unique_incidents(group, "incident_id"),
    )
    uf_order = sorted(impacts_by_uf, key=lambda key: (-impacts_by_uf[key], key))
    site_order = sorted(impacts_by_site, key=lambda key: (-impacts_by_site[key], key))
    type_order = sorted(impacts_by_type, key=lambda key: (-impacts_by_type[key], key))
    infra_order = sorted(infra_by_uf, key=lambda key: (-infra_by_uf[key], key))
    chart_cols = st.columns(2)
    with chart_cols[0]:
        st.subheader("Contagem de impactos por UF")
        st.plotly_chart(build_donut(uf_order, [impacts_by_uf[key] for key in uf_order]), use_container_width=True)
        total_impacts_by_uf = sum(impacts_by_uf.values())
        concentration_entries = sorted(
            impacts_by_uf.items(), key=lambda item: (-item[1], item[0])
        )
        if total_impacts_by_uf:
            concentration_values = " | ".join(
                f"{uf}: {impacts / total_impacts_by_uf * 100:.1f}%".replace(".", ",")
                for uf, impacts in concentration_entries
            )
            st.caption(f"Concentração: {concentration_values}.")
        else:
            st.caption("Concentração: sem dados.")
    with chart_cols[1]:
        st.subheader("Tipos de impactos")
        st.plotly_chart(build_bar_chart(type_order, [impacts_by_type[key] for key in type_order]), use_container_width=True)
        st.caption(top_summary("Incidentes únicos por tipo de impacto", impacts_by_type))
    chart_cols = st.columns(2)
    with chart_cols[0]:
        st.subheader("Incidentes únicos de infraestrutura por UF")
        st.plotly_chart(build_bar_chart(infra_order, [infra_by_uf[key] for key in infra_order]), use_container_width=True)
        st.caption(top_summary("UFs com mais incidentes únicos", infra_by_uf))
    with chart_cols[1]:
        st.subheader("Impacto por tipo de site")
        st.plotly_chart(build_bar_chart(site_order, [impacts_by_site[key] for key in site_order], horizontal=True), use_container_width=True)
        st.caption(top_summary("Tipos de site mais impactados", impacts_by_site))

    st.subheader("Impactos e incidentes únicos de infraestrutura por UF")
    all_uf_codes = set(impacts_by_uf) | set(infra_by_uf)
    comparison_order = sorted(
        all_uf_codes,
        key=lambda key: (-max(impacts_by_uf.get(key, 0), infra_by_uf.get(key, 0)), key),
    )
    comparison = go.Figure()
    comparison.add_bar(name="Impactos", x=comparison_order, y=[impacts_by_uf.get(key, 0) for key in comparison_order], marker_color=IMPACT_COLOR)
    comparison.add_bar(name="Incidentes únicos de infraestrutura", x=comparison_order, y=[infra_by_uf.get(key, 0) for key in comparison_order], marker_color=INFRASTRUCTURE_COLOR)
    comparison.update_layout(
        barmode="group", height=340, margin={"l": 12, "r": 18, "t": 20, "b": 36},
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font={"color": "#444", "family": "Inter, sans-serif"},
        xaxis={"showgrid": False}, yaxis={"showgrid": True, "gridcolor": "#e5e5e5", "rangemode": "tozero"},
        legend={"orientation": "h", "y": 1.12},
    )
    st.plotly_chart(comparison, use_container_width=True)
    summary_parts = []
    for state in comparison_order:
        impacts = impacts_by_uf.get(state, 0)
        infrastructure = infra_by_uf.get(state, 0)
        average = impacts / infrastructure if infrastructure else 0
        summary_parts.append(f"{state}: {impacts:g} impactos / {infrastructure:g} incidentes únicos ({average:.2f} impactos por incidente)")
    st.caption("Impactos por incidente único de infraestrutura: " + (" | ".join(summary_parts) if summary_parts else "sem dados") + ".")

    st.subheader("Analítico")
    table_uf = st.selectbox("Filtrar tabela por UF", ["Todas"] + sorted({record["uf"] for record in filtered}))
    table_records = filtered if table_uf == "Todas" else [record for record in filtered if record["uf"] == table_uf]
    table_columns = list(dict.fromkeys(key for record in table_records for key in record["source"]))
    if table_records and table_columns:
        table_data = [
            {column: record["source"].get(column, "") for column in table_columns}
            for record in table_records
        ]
        st.dataframe(pd.DataFrame(table_data), use_container_width=True, hide_index=True)
    else:
        st.info("Nenhum registro para os filtros selecionados.")
    st.caption(f"Linhas exibidas: {len(table_records)} de {len(filtered)} ({'todas as UFs' if table_uf == 'Todas' else f'UF {table_uf}'}).")

    st.subheader("Incidentes abertos acima de 120 horas")
    image_file = st.file_uploader(
        "Importar imagem da tabela de incidentes abertos", type=["png", "jpg", "jpeg", "webp"],
        key="table_image",
    )
    if image_file:
        st.image(image_file, use_container_width=True)


if __name__ == "__main__":
    main()
