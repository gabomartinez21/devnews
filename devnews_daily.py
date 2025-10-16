import os, re, time, smtplib, feedparser, requests, datetime, html
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from openai import OpenAI
import json

# --- Helper: strip HTML to text ---
def strip_html_to_text(raw: str, max_len: int = 280) -> str:
    try:
        from bs4 import BeautifulSoup as _BS
        txt = _BS(raw or "", "html.parser").get_text(" ", strip=True)
    except Exception:
        txt = re.sub(r"<[^>]+>", " ", raw or "")
    txt = re.sub(r"\s+", " ", txt).strip()
    if max_len and len(txt) > max_len:
        txt = txt[:max_len-1].rstrip() + "…"
    return txt

# --- Load config ---
load_dotenv()
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASS = os.getenv("SMTP_PASS")
MAIL_TO = [e.strip() for e in os.getenv("MAIL_TO", "").split(",") if e.strip()]

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

MIN_ITEMS = int(os.getenv("MIN_ITEMS", "5"))
MAX_ITEMS = int(os.getenv("MAX_ITEMS", "10"))

PRIORITY_KEYWORDS = [k.strip().lower() for k in os.getenv("PRIORITY_KEYWORDS", "").split(",") if k.strip()]
EXCLUDE_KEYWORDS = [k.strip().lower() for k in os.getenv("EXCLUDE_KEYWORDS", "").split(",") if k.strip()]

if not OPENAI_API_KEY:
    raise SystemExit("Missing OPENAI_API_KEY in environment")
if not SMTP_USER or not SMTP_PASS or not MAIL_TO:
    raise SystemExit("Missing SMTP_USER/SMTP_PASS/MAIL_TO in environment")

# --- Paths ---
BASE = os.path.dirname(__file__)
with open(os.path.join(BASE, "sources.json"), "r") as f:
    SOURCES = json.load(f)
with open(os.path.join(BASE, "email_template.html"), "r", encoding="utf-8") as f:
    HTML_TEMPLATE = f.read()

# --- Utils ---
def normalize_text(t: str) -> str:
    t = re.sub(r"\s+", " ", t or "").strip()
    return t

def fetch_url_snippet(url: str, timeout=10) -> str:
    try:
        r = requests.get(url, timeout=timeout, headers={"User-Agent":"Mozilla/5.0 (DevNews Bot)"})
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        # try common meta
        desc = ""
        m = soup.find("meta", attrs={"name":"description"}) or soup.find("meta", attrs={"property":"og:description"})
        if m and m.get("content"):
            desc = m["content"]
        else:
            # fall back to first paragraph
            p = soup.find("p")
            if p:
                desc = p.get_text(" ", strip=True)
        return normalize_text(desc)[:300]
    except Exception:
        return ""

def dedupe(items, key=lambda x: x["link"]):
    seen = set()
    out = []
    for it in items:
        k = key(it)
        if k and k not in seen:
            out.append(it); seen.add(k)
    return out

def rank_items(items):
    # Priority by keyword match, then recency
    def score(it):
        s = 0
        title = (it.get("title") or "").lower()
        summary = (it.get("summary") or "").lower()
        text = f"{title} {summary}"
        if PRIORITY_KEYWORDS:
            s += sum(3 for kw in PRIORITY_KEYWORDS if kw in text)
        if EXCLUDE_KEYWORDS and any(ek in text for ek in EXCLUDE_KEYWORDS):
            s -= 5
        # recency bonus
        published = it.get("published_parsed")
        if published:
            age_hours = (time.time() - time.mktime(published)) / 3600.0
            s += max(0, 48 - age_hours) * 0.05  # favor last ~2 days
        return s
    return sorted(items, key=score, reverse=True)

# --- Collect RSS items ---
def collect_items():
    items = []
    for bucket, feeds in SOURCES.items():
        for url in feeds:
            try:
                parsed = feedparser.parse(url)
                for e in parsed.entries[:20]:
                    link = e.get("link") or ""
                    title = normalize_text(e.get("title"))
                    summary = normalize_text(e.get("summary") or e.get("description") or "")
                    summary = strip_html_to_text(summary, 280)
                    if not summary:
                        summary = fetch_url_snippet(link)
                    items.append({
                        "bucket": bucket,
                        "title": title,
                        "link": link,
                        "summary": summary,
                        "published_parsed": e.get("published_parsed") or e.get("updated_parsed"),
                    })
            except Exception:
                continue
    return dedupe(items)

# --- OpenAI helpers ---


client = OpenAI(api_key=OPENAI_API_KEY)

# --- Quiz helpers & fallback bank ---
QUIZ_FALLBACK = [
    {
        "q": "¿Qué hook de React memoiza el resultado de un cálculo costoso?",
        "choices": ["A) useEffect", "B) useMemo", "C) useCallback", "D) useReducer"],
        "answer": "B",
        "explanation": "useMemo devuelve un valor memoizado basado en dependencias."
    },
    {
        "q": "React Native: ¿qué mejora más el rendimiento de una FlatList con ítems de tamaño fijo?",
        "choices": [
            "A) Cambiar ScrollView por FlatList",
            "B) Usar keyExtractor y getItemLayout correctamente",
            "C) Forzar re-render con extraData en cada frame",
            "D) Desactivar virtualization"
        ],
        "answer": "B",
        "explanation": "getItemLayout evita cálculos de layout en tiempo de scroll y mejora el rendimiento."
    },
    {
        "q": "TypeScript: ¿cuál es la ventaja de usar genéricos frente a 'any'?",
        "choices": [
            "A) Menor tamaño de bundle",
            "B) Ejecuta más rápido en tiempo de ejecución",
            "C) Conserva la información de tipos entre entrada y salida",
            "D) Elimina la necesidad de interfaces"
        ],
        "answer": "C",
        "explanation": "Los genéricos mantienen relaciones de tipos (input/output), cosa que 'any' pierde."
    },
    {
        "q": "FastAPI: ¿cómo defines un endpoint POST correcto?",
        "choices": [
            "A) @app.get('/item')",
            "B) @app.post('/item')",
            "C) @router.fetch('/item')",
            "D) @app.route('/item', methods=['FETCH'])"
        ],
        "answer": "B",
        "explanation": "FastAPI usa decoradores HTTP específicos como @app.post para endpoints POST."
    },
    {
        "q": "Algoritmos: complejidad temporal de la búsqueda binaria en el peor caso",
        "choices": ["A) O(n)", "B) O(n log n)", "C) O(log n)", "D) O(1)"],
        "answer": "C",
        "explanation": "La búsqueda binaria divide el espacio de búsqueda a la mitad en cada paso: O(log n)."
    }
]

def _normalize_quiz(questions):
    out = []
    for q in questions or []:
        qtext = q.get("q")
        choices = q.get("choices") or []
        ans = (q.get("answer") or "").strip().upper()
        exp = q.get("explanation") or ""
        if not qtext or len(choices) < 4 or ans not in {"A","B","C","D"}:
            continue
        out.append({
            "q": str(qtext),
            "choices": [str(c) for c in choices[:4]],
            "answer": ans,
            "explanation": str(exp)
        })
    return out

def _pad_quiz(questions, target=5):
    existing_qs = {q["q"] for q in questions}
    for fb in QUIZ_FALLBACK:
        if len(questions) >= target:
            break
        if fb["q"] not in existing_qs:
            questions.append(fb)
            existing_qs.add(fb["q"])
    # Si aún faltan, repetir desde el inicio (raro, pero seguro)
    i = 0
    while len(questions) < target and i < len(QUIZ_FALLBACK):
        questions.append(QUIZ_FALLBACK[i])
        i += 1
    return questions[:target]

def summarize_with_openai(items):
    # build prompt
    bullet_ctx = "\n".join([f"- {it['title']} — {it['link']}\n  {it['summary']}" for it in items])
    system = (
        "Eres un editor técnico para desarrolladores. "
        "Resume en español latino, claro y conciso, destacando impacto para frontend/backend, "
        "productividad y decisiones técnicas. Incluye 1 idea de acción por item."
    )
    json_hint = """{
    "items":[
      {"title":"...","link":"...","summary":"...","why":"...","action":"..."}
    ]
  }"""
    user = f"""Tengo estas noticias (título, enlace y resumen).
Condénsalas en 5 a 10 bullets con: **título corto**, 1-2 líneas de contexto, *por qué importa*, y *acción sugerida*.
Devuelve JSON con esta forma:
{json_hint}
Noticias:\n{bullet_ctx}
"""
    try:
        resp = client.responses.create(
            model="gpt-4.1-mini",
            input=[{"role":"system","content":system},{"role":"user","content":user}],
            temperature=0.3,
            max_output_tokens=1200,
        )
        content = resp.output_text or ""
        import json as _json, re as _re
        m = _re.search(r'\{.*\}', content, _re.S)
        data = _json.loads(m.group(0)) if m else {"items": []}
        return data.get("items", [])
    except Exception:
        # Fallback: return minimal mapping of original items
        return [
            {
                "title": it.get("title", ""),
                "link": it.get("link", ""),
                "summary": it.get("summary", ""),
                "why": "Relevante para mantenerse al día.",
                "action": "Lee el artículo y toma 1 nota aplicable."
            }
            for it in items
        ]

def build_quiz_with_openai():
    prompt = """Genera un mini‑quiz de 5 preguntas (opción múltiple) sobre:
React, React Native, TypeScript, Node.js, Python, FastAPI, algoritmos, arquitectura y diseño de producto.
Nivel intermedio‑avanzado. Varía los temas. Devuelve JSON:
{
 "questions":[
   {"q":"...", "choices":["A) ...","B) ...","C) ...","D) ..."], "answer":"B", "explanation":"..."}
 ]
}"""
    try:
        resp = client.responses.create(
            model="gpt-4.1-mini",
            input=prompt,
            temperature=0.2,
            max_output_tokens=900,
        )
        content = resp.output_text or ""
        import json as _json, re as _re
        m = _re.search(r'\{.*\}', content, _re.S)
        data = _json.loads(m.group(0)) if m else {"questions": []}
        questions = _normalize_quiz(data.get("questions", []))
        return _pad_quiz(questions, target=5)
    except Exception:
        return _pad_quiz([], target=5)

# --- Email ---
def send_email(subject: str, html_body: str):
    msg = MIMEMultipart("alternative")
    msg["From"] = SMTP_USER
    msg["To"] = ", ".join(MAIL_TO)
    msg["Subject"] = subject

    part = MIMEText(html_body, "html", "utf-8")
    msg.attach(part)

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
        server.starttls()
        server.login(SMTP_USER, SMTP_PASS)
        server.sendmail(SMTP_USER, MAIL_TO, msg.as_string())

def main():
    all_items = collect_items()
    ranked = rank_items(all_items)
    desired = max(MIN_ITEMS, min(MAX_ITEMS, 10))
    picked = ranked[: min(desired, len(ranked))]

    # Summarize and quiz
    summary_items = summarize_with_openai(picked)
    if not summary_items:
        summary_items = [
            {"title": it.get("title",""), "link": it.get("link",""), "summary": it.get("summary",""),
             "why": "Actualización relevante.", "action": "Revisar cambios y anotar impacto."}
            for it in picked
        ]
    quiz = build_quiz_with_openai()

    # Render HTML
    def li_news(it):
        title = html.escape(strip_html_to_text(it.get("title",""), 180))
        link = html.escape(it.get("link",""))
        summary = html.escape(strip_html_to_text(it.get("summary",""), 300))
        why = html.escape(strip_html_to_text(it.get("why",""), 200))
        action = html.escape(strip_html_to_text(it.get("action",""), 120))
        return (
            f'<li style="margin-bottom:12px;">'
            f'<a href="{link}"><strong>{title}</strong></a><br>'
            f'{summary}<br>'
            f'<em>Por qué importa:</em> {why}<br>'
            f'<em>Acción:</em> {action}'
            f'</li>'
        )

    def li_q(q):
        choices = "".join([f"<div>{html.escape(c)}</div>" for c in q.get("choices",[])])
        return f"<li><strong>{html.escape(q['q'])}</strong>{choices}</li>"

    def li_ans(q, idx):
        return f"<li><strong>P{idx+1}:</strong> {html.escape(q.get('answer',''))} — {html.escape(q.get('explanation',''))}</li>"

    news_html = "\n".join(li_news(x) for x in summary_items)
    quiz_q_html = "\n".join(li_q(x) for x in quiz)
    quiz_a_html = "\n".join(li_ans(x, i) for i,x in enumerate(quiz))

    template = HTML_TEMPLATE
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-5)))  # America/Lima
    html_out = template.replace("{{run_date}}", now.strftime("%A, %d %B %Y %H:%M (America/Lima)")) \
                       .replace("{{n_items}}", str(len(summary_items))) \
                       .replace("{{news_items}}", news_html) \
                       .replace("{{quiz_questions}}", quiz_q_html) \
                       .replace("{{quiz_answers}}", quiz_a_html)

    subject = f"Daily Dev News + Quiz — {now.strftime('%Y-%m-%d')}"
    send_email(subject, html_out)

if __name__ == "__main__":
    main()
