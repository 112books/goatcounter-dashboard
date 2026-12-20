import json, sys, os
from datetime import datetime, timezone

def safe_get(data, key, default=None):
    if data is None:
        return default
    return data.get(key, default)

def extract_lang(path):
    """Detecta idioma del primer o segon segment si és ca/es/en/fr/de/it/pt."""
    LANGS = {'ca', 'es', 'en', 'fr', 'de', 'it', 'pt'}
    parts = [p for p in path.strip('/').split('/') if p]
    if parts and parts[0] in LANGS:
        return parts[0]
    if len(parts) >= 2 and parts[1] in LANGS:
        return parts[1]
    return None

def extract_section(path):
    """Retorna el primer segment significatiu de la ruta (secció principal)."""
    LANGS = {'ca', 'es', 'en', 'fr', 'de', 'it', 'pt'}
    if not path:
        return 'inici'
    parts = [p for p in path.strip('/').split('/') if p]
    if not parts:
        return 'inici'
    idx = 1 if parts[0] in LANGS else 0
    if idx == 0 and len(parts) > 1 and parts[1] in LANGS:
        idx = 2
    return parts[idx] if idx < len(parts) else 'inici'

def norm_items(items):
    """Normalitza [{name,id,count}] des de resposta GoatCounter API v0 stats/{page}.
    Suporta tant count directe com stats[].daily (format antic)."""
    out = []
    for item in items:
        name = (item.get("name") or item.get("browser") or item.get("system") or
                item.get("size") or item.get("location") or item.get("id") or "Desconegut")
        count = item.get("count", 0)
        if not count:
            count = sum(
                s.get("daily", 0) or s.get("count", 0)
                for s in item.get("stats", [])
            ) or item.get("total", 0)
        if count > 0:
            out.append({"name": name, "id": item.get("id", name), "count": count})
    return sorted(out, key=lambda x: x["count"], reverse=True)

def main():
    if len(sys.argv) < 5:
        print("Us: process-analytics.py <input.json> <output.json> <start> <end>")
        sys.exit(1)

    input_file  = sys.argv[1]
    output_file = sys.argv[2]
    start_date  = sys.argv[3]
    end_date    = sys.argv[4]

    try:
        with open(input_file) as f:
            raw = json.loads(f.read().strip())
    except (json.JSONDecodeError, FileNotFoundError) as e:
        print(f"Error: {e}")
        sys.exit(1)

    hits_data = safe_get(raw, "hits_data") or {}
    hits_list = safe_get(hits_data, "hits") or []

    # Guard: si /stats/hits ha fallat (resposta null o buida) no sobreescriguis
    # un analytics.json que ja tenia pàgines; evita perdre el detall per un error
    # transitori de l'API.
    if not hits_list and os.path.exists(output_file):
        try:
            with open(output_file) as f:
                previous = json.load(f)
            if previous.get("hits"):
                print("WARN: /stats/hits buit; es conserva l'analytics.json existent")
                return
        except (json.JSONDecodeError, OSError):
            pass

    by_lang     = {}
    by_section  = {}
    total       = 0
    hits_by_day = {}
    hits_pages  = {}
    pages_daily    = {}
    sections_daily = {}

    for path_item in hits_list:
        path    = path_item.get("path", "")
        lang    = extract_lang(path)
        section = extract_section(path)
        path_total = 0

        for stat in path_item.get("stats", []):
            date  = (stat.get("day") or "")[:10]
            count = stat.get("daily", 0)
            if not count:
                continue
            total      += count
            path_total += count
            if lang:
                by_lang[lang]       = by_lang.get(lang, 0) + count
            by_section[section] = by_section.get(section, 0) + count
            if date:
                hits_by_day[date] = hits_by_day.get(date, 0) + count
                # Desglossament diari per pàgina i per secció: permet filtrar
                # el dashboard per dia/setmana/mes/trimestre/any.
                pages_daily.setdefault(path, {})
                pages_daily[path][date] = pages_daily[path].get(date, 0) + count
                sections_daily.setdefault(section, {})
                sections_daily[section][date] = sections_daily[section].get(date, 0) + count

        if path_total > 0:
            hits_pages[path] = hits_pages.get(path, 0) + path_total

    hits_by_day_list = [{"date": k, "count": v} for k, v in sorted(hits_by_day.items())]

    # Total i serie diaria reals de /stats/total: /stats/hits nomes retorna les
    # 100 pagines mes visitades i la seva suma queda curta.
    _td = safe_get(raw, "total_data") or {}
    _tdays = {}
    for _st in (_td.get("stats") or []):
        _d = str(_st.get("day") or "")[:10]
        if len(_d) == 10:
            _tdays[_d] = int(_st.get("daily") or 0)
    if _tdays:
        _first = next((d for d, c in sorted(_tdays.items()) if c > 0), None)
        hits_by_day_list = [
            {"date": d, "count": c} for d, c in sorted(_tdays.items())
            if _first is None or d >= _first
        ]
    if _td.get("total"):
        total = int(_td["total"])
    hits_top = sorted(
        [{"path": k, "count": v} for k, v in hits_pages.items()],
        key=lambda x: x["count"], reverse=True
    )[:30]

    def sort_daily(daily_map):
        """Ordena per total desc i, dins de cada clau, les dates ascendentment."""
        return {
            key: dict(sorted(series.items()))
            for key, series in sorted(
                daily_map.items(), key=lambda kv: sum(kv[1].values()), reverse=True
            )
        }

    total_data   = safe_get(raw, "total_data") or {}
    total_unique = safe_get(total_data, "total_unique") or 0

    # GoatCounter API v0: GET /stats/{page} → {"stats": [{id, name, count}]}
    browsers_raw  = safe_get(safe_get(raw, "browsers")  or {}, "stats") or []
    systems_raw   = safe_get(safe_get(raw, "systems")   or {}, "stats") or []
    sizes_raw     = safe_get(safe_get(raw, "sizes")     or {}, "stats") or []
    locations_raw = safe_get(safe_get(raw, "locations") or {}, "stats") or []
    refs_raw      = safe_get(safe_get(raw, "refs")      or {}, "stats") or []

    output = {
        "generated":    datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
        "period":       {"start": start_date, "end": end_date},
        "total":        total,
        "total_unique": total_unique,
        "hits_by_day":  hits_by_day_list,
        "hits":         hits_top,
        "by_lang":      by_lang,
        "by_section":   by_section,
        "pages_daily":    sort_daily(pages_daily),
        "sections_daily": sort_daily(sections_daily),
        "browsers":     norm_items(browsers_raw),
        "systems":      norm_items(systems_raw),
        "sizes":        norm_items(sizes_raw),
        "locations":    norm_items(locations_raw),
        "refs":         norm_items(refs_raw),
    }

    os.makedirs(os.path.dirname(os.path.abspath(output_file)), exist_ok=True)
    with open(output_file, "w") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)

    print(
        f"Analytics processats: {total} visites, {len(hits_by_day_list)} dies, "
        f"{len(pages_daily)} pàgines i {len(sections_daily)} seccions amb detall diari"
    )

if __name__ == "__main__":
    main()
