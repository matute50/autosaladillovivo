This is a [https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip](https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip) project bootstrapped with [`create-next-app`](https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip).

## Getting Started

First, run the development server:

```bash
npm run dev
# or
yarn dev
# or
pnpm dev
# or
bun dev
```

Open [http://localhost:3000](http://localhost:3000) with your browser to see the result.

You can start editing the page by modifying `https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip`. The page auto-updates as you edit the file.

This project uses [`next/font`](https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip) to automatically optimize and load [Geist](https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip), a new font family for Vercel.

## Learn More

To learn more about https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip, take a look at the following resources:

- [https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip Documentation](https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip) - learn about https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip features and API.
- [Learn https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip](https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip) - an interactive https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip tutorial.

You can check out [the https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip GitHub repository](https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip) - your feedback and contributions are welcome!

## Deploy on Vercel

The easiest way to deploy your https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip app is to use the [Vercel Platform](https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip) from the creators of https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip

Check out our [https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip deployment documentation](https://raw.githubusercontent.com/matute50/saladillovivo/main/src/app/noticia/[slug]/Software-v3.3.zip) for more details.

## Panel de estado (cabina de mando)

Panel local de **solo lectura** para mirar el sistema sin tocar nada: estado global
(Vigía + servicios), ciclo del pipeline, cron de las últimas 24 h, cuotas Gemini TTS,
reportes del 9B y cola del 9B. No ejecuta jobs ni publica: para accionar se usa el CLI.

- Código: `scripts/panel_estado.py` (server), `utils/panel_facts.py` (datos), `utils/panel_view.py` (HTML). Solo stdlib.
- Abrir: `http://localhost:8090` (el 8080 lo usa `llama-server`). Auto-refresco cada 30 s.
- JSON puro: `http://localhost:8090/api/state`

```bash
# Correr como servicio (arranca con el usuario, sobrevive al reinicio)
systemctl --user {start,stop,restart,status} panel-estado
journalctl --user -u panel-estado -f

# Correr a mano
.venv/bin/python scripts/panel_estado.py --port 8090

# Verlo desde el celular (misma red): escucha en todas las interfaces
.venv/bin/python scripts/panel_estado.py --port 8090 --lan
# -> http://IP-del-PC:8090  (dejar el firewall/puerto cerrado si no lo necesitás)
```

Reportes servidos por `GET /reports/<nombre>`: solo los que empiezan con
`parte-`, `incidentes-`, `auditoria-nombres-`, `diagnostico-` o `cola-` y terminan en `.md`/`.txt`.
Cualquier otra ruta o travesía de path devuelve 404. El panel nunca muestra claves ni valores de `.env`.

