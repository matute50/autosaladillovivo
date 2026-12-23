# Panel de estado accesible desde cualquier red (solo para Matias)

Fecha: 2026-12-22 · Rama: `feat/panel-estado` · Baseline: commit `8a19b106`

## Intento y por qué

Hoy el panel escucha solo en `127.0.0.1:8090` (verificado con `ss`: un único listener). Matias quiere
abrirlo desde **cualquier dispositivo propio, en cualquier red** — celular, PC de Windows, red ajena — y
**solo él**. No es una página pública: es la cabina de mando de su máquina.

## Restricción decisiva (encontrada en el reconocimiento)

El panel lee el estado **del PC**: `~/.hermes/cache/vigia_state`, `~/.hermes/reports/*.md`,
`cycle_summary.json`, `executions.db` y `systemctl --user`. Cualquier despliegue en Vercel o en un host
remoto no tiene ese filesystem ni systemd: la página saldría con todos los bloques en "sin datos".
Por eso **Vercel queda descartado** para esto.

Ya existe el camino: **ZeroTier está instalado y activo** en el host.
- Interfaz `zteywxcdhu`, IP `10.174.202.145/24`, red propia "saladillo vivo" (el ID de red no se publica acá: se ve con `zerotier-cli listnetworks` en el host), status `OK`, tipo `PRIVATE`.
- Matias ya usa esa red para llegar al PC desde Windows. Plan gratuito ZeroTier Personal: 10 dispositivos, 1 red.
- `ufw` está **inactivo**: hoy la máquina no filtra puertos, así que exponerse en `0.0.0.0` deja el panel
  abierto en la red de casa.

## Enfoques considerados

1. **Túnel ZeroTier (elegido).** El panel escucha en la red overlay que ya está andando: privada,
   cifrada端到 end, sin abrir puertos en el router, sin URL pública. Cero dependencias nuevas.
   Trade-off: exige que el PC esté prendido y que cada dispositivo tenga ZeroTier y esté autorizado.
2. **Cloudflare Tunnel / ngrok.** Funciona y no requiere app en el teléfono, pero publica la página en
   internet y obliga a sumar una capa de acceso (Access/OTP) encima. Para "solo yo" es más superficie
   que la red privada que ya existe.
3. **Vercel con snapshot** (el PC empuja el estado a Supabase y una ruta Next lo muestra). Único enfoque
   que muestra algo cuando el PC está caído. Descartado por ahora: requiere Supabase + Next.js, que el
   diseño original del panel excluye, y su gancho (página pública) choca con "solo para mí".

## Diseño elegido

**Dos listeners en el mismo puerto 8090**, sin firewall ni TLS nuevos:
- `127.0.0.1` — para abrirlo desde el propio PC (si el panel solo escuchara en la IP ZeroTier, localhost
  dejaría de contestar).
- La IP ZeroTier de la máquina — para cualquier red, solo dispositivos de la red `saladillo vivo`.

Reglas:
- La IP ZeroTier se **descubre al arrancar** leyendo `ip -j -4 addr show` y tomando las interfaces cuyo
  nombre empieza con `zt`. **No** se usa `zerotier-cli`: requiere root (`authtoken.secret` no legible por
  el usuario), y el panel corre como servicio `--user`.
- Si ZeroTier no está arriba al arrancar (o la CLI/IP falla), el panel arranca igual en loopback y avisa;
  un reintento cada 60 s agrega la escucha cuando la red virtual vuelve, sin reiniciar el servicio.
- El primer host de la lista es el primario: si ese bind falla (puerto ocupado), `main` devuelve 1 igual
  que hoy. Un fallo solo en ZeroTier no tumba el panel.
- `--lan` sigue existiendo y significa `0.0.0.0` (supone exponerse también en la red de casa; cubre
  ZeroTier y anula los listeners separados).
- El tráfico ya viaja cifrado por ZeroTier: no se suma TLS.
- El servicio systemd no cambia de comando; el nuevo comportamiento es el default.

## Metas, no-metas, anti-meta

- **Meta:** abrir `http://10.174.202.145:8090` desde el celular o desde el PC de Windows en cualquier red.
- **No-metas:** pública, con login propio, con HTTPS, integrada al sitio, con Supabase.
- **Anti-meta:** que el panel quede accesible desde el WiFi de casa o desde internet. Por eso se eligen
  dos listeners en vez de `0.0.0.0`, aunque cueste unos pocos más de líneas.

## Resto para quien implementa

- Dónde vive el descubrimiento y cómo se prueba sin tocar sockets.
- Cómo se prueban dos listeners en un puerto libre sin depender de la IP ZeroTier real (`127.0.0.2` es
  loopback y sirve como stand-in determinista).
- Cómo se documenta en el README el paso de autorizar dispositivos en `my.zerotier.com`.
