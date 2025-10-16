# Daily Dev News + Quiz

Un bot diario que te envía por email **5–10 noticias esenciales** para crecer como dev (React, React Native, TypeScript, Node.js, Python, FastAPI, algoritmos, diseño de producto), más **un mini‑quiz de 5 preguntas**.

## Cómo usarlo localmente

1. Crea un entorno:
   ```bash
   python -m venv .venv && source .venv/bin/activate  # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```
2. Copia `.env.example` a `.env` y completa:
   - `OPENAI_API_KEY` (desde https://platform.openai.com/)
   - `SMTP_USER` tu Gmail y `SMTP_PASS` **App Password** (no tu clave normal)
   - `MAIL_TO` con una o más direcciones separadas por coma

3. Ejecuta:
   ```bash
   python devnews_daily.py
   ```

## Despliegue con GitHub Actions (recomendado)

1. Sube este repo a GitHub.
2. Ve a **Settings → Secrets and variables → Actions → New repository secret** y crea:
   - `OPENAI_API_KEY`
   - `SMTP_HOST=smtp.gmail.com`
   - `SMTP_PORT=587`
   - `SMTP_USER`
   - `SMTP_PASS` (App Password de Gmail)
   - `MAIL_TO` (una o varias direcciones)
3. El workflow corre **todos los días 13:30 UTC (08:30 Lima)**.

## Personalizar fuentes

Edita `sources.json`. Puedes agregar feeds RSS de tus blogs favoritos (p. ej. `https://overreacted.io/rss.xml`, `https://kentcdodds.com/blog/rss.xml`, etc.).
Ajusta prioridades con `PRIORITY_KEYWORDS` y exclusiones con `EXCLUDE_KEYWORDS` en el `.env` o en los secrets del workflow.

## Notas técnicas

- Usa la **Responses API** de OpenAI con el modelo `gpt-4.1-mini` para resumir y crear el quiz.
- Hace dedupe de enlaces, prioriza por keywords y **recencia** (~48h).
- Envía email en **HTML** por SMTP (TLS).
- Plantilla editable en `email_template.html`.

## Troubleshooting

- Gmail bloquea el login: usa **App Password** y activa 2FA.
- No llegan noticias: revisa `sources.json` y conexión saliente del runner.
- Demasiados ítems irrelevantes: afina `PRIORITY_KEYWORDS` y `EXCLUDE_KEYWORDS`.

¡Listo! Tendrás un briefing diario accionable + quiz para subir de nivel 🚀
