# scch/kernel

Das Betriebssystem für Ihre Organisation. Entwickelt vom Software Competence Center Hagenberg (SCCH).

Dieses README beschreibt, wie die Anwendung bereitgestellt (deployt) und lokal in Visual Studio Code entwickelt wird. Fachliche und technische Details stehen im Ordner [`docs/`](docs/README.md).

## Inhalt

1. [Architektur im Überblick](#architektur-im-überblick)
2. [Voraussetzungen](#voraussetzungen)
3. [Schnellstart mit Docker Compose](#schnellstart-mit-docker-compose)
4. [Konfiguration](#konfiguration)
5. [Erster Start und Ersteinrichtung](#erster-start-und-ersteinrichtung)
6. [Produktivbetrieb hinter einem Reverse Proxy (HTTPS)](#produktivbetrieb-hinter-einem-reverse-proxy-https)
7. [Datenbank und Migrationen](#datenbank-und-migrationen)
8. [Updates einspielen](#updates-einspielen)
9. [Sicherung und Wiederherstellung](#sicherung-und-wiederherstellung)
10. [Überwachung](#überwachung)
11. [Sicherheits-Checkliste](#sicherheits-checkliste)
12. [Fehlersuche](#fehlersuche)
13. [Entwicklung mit Visual Studio Code](#entwicklung-mit-visual-studio-code)

## Architektur im Überblick

Drei Container, gestartet über `docker-compose.yml`:

| Dienst | Image / Build | Aufgabe | Port |
|--------|---------------|---------|------|
| `frontend` | `./frontend` (Node 22 Build, danach nginx 1.27) | liefert die React-Anwendung aus und leitet `/api/` und `/health` an das Backend weiter | 80 im Container, 8080 am Host |
| `backend` | `./backend` (Python 3.12, FastAPI mit uvicorn) | REST-API, Anmeldung, Geschäftslogik, Migrationen beim Start | 8080 (nur im Compose-Netz) |
| `db` | `postgres:16-alpine` | persistente Daten im Volume `pgdata` | 5432 (nur im Compose-Netz) |

Nach außen ist nur das Frontend erreichbar. Browser und API teilen sich dieselbe Adresse: Das Frontend wird mit `VITE_API_URL=/api` gebaut, nginx reicht alle Anfragen unter `/api/` an `http://backend:8080` weiter. Dadurch braucht die Anwendung keine zweite öffentliche Adresse.

```
Browser --> frontend (nginx) --/api/--> backend (FastAPI) --> db (PostgreSQL)
```

## Voraussetzungen

- Docker Engine 24 oder neuer mit dem Compose-Plugin (`docker compose`)
- 2 GB freier Arbeitsspeicher und rund 2 GB Plattenplatz für Images und Datenbank
- Internetzugang beim ersten Build (Basis-Images, npm- und pip-Pakete)
- Für den Produktivbetrieb: eine Domain und ein Reverse Proxy, der HTTPS terminiert

## Schnellstart mit Docker Compose

```bash
# 1. Repository holen und hineinwechseln
git clone <repository-url> kernel
cd kernel

# 2. .env mit zufälligen Geheimnissen anlegen (Pflicht, ohne sie startet Compose nicht)
sh scripts/init-env.sh                                             # Linux, macOS, Git Bash
# Windows PowerShell:
# powershell -ExecutionPolicy Bypass -File scripts\init-env.ps1

# 3. Bauen und starten
docker compose up --build -d

# 4. Status prüfen
docker compose ps
curl -f http://localhost:8080/health
```

Danach ist die Anwendung unter <http://localhost:8080> erreichbar.

Das Skript kopiert `.env.example` nach `.env` und trägt zufällige Werte für `JWT_SECRET` und `POSTGRES_PASSWORD` ein. Eine vorhandene `.env` überschreibt es nie. Alternativ legen Sie die Datei von Hand an: `cp .env.example .env` und beide Werte ausfüllen (`openssl rand -hex 32` und `openssl rand -hex 16`).

**Wichtig:** `JWT_SECRET` und `POSTGRES_PASSWORD` müssen bei jedem `docker compose`-Aufruf gesetzt sein, auch bei `down`, `logs` oder `up` nach einem Neustart des Servers. Compose liest dafür automatisch die Datei `.env` im Projektordner. Die echte `.env` gehört nicht ins Repository (sie steht in `.gitignore`).

Wird `JWT_SECRET` nach dem ersten Start geändert, werden alle bestehenden Sitzungen ungültig. Wird `POSTGRES_PASSWORD` nach der ersten Initialisierung des Volumes geändert, muss das Passwort auch in der Datenbank geändert werden (`ALTER USER`), sonst kann das Backend nicht mehr verbinden.

## Konfiguration

Alle Einstellungen kommen aus Umgebungsvariablen des Backend-Containers. `docker-compose.yml` liest sie aus der `.env`; die Vorlage mit allen Variablen ist [`.env.example`](.env.example).

| Variable | Pflicht | Standard | Bedeutung |
|----------|---------|----------|-----------|
| `DATABASE_URL` | ja | in Compose gesetzt | PostgreSQL-Verbindung, Format `postgresql://benutzer:passwort@host:5432/datenbank` |
| `JWT_SECRET` | ja | keiner | Schlüssel zum Signieren der Sitzungstoken |
| `POSTGRES_PASSWORD` | ja (Compose) | keiner | Passwort des Datenbankbenutzers |
| `ENVIRONMENT` | nein | `local` | `local`, `dev`, `staging` oder `prod`. Bei `prod` ist die API-Dokumentation (`/api/docs`) abgeschaltet; außerhalb von `local` sendet das Backend den HSTS-Header |
| `CORS_ORIGINS` | ja im Betrieb | `http://localhost:8080` (Compose) | Erlaubte Browser-Ursprünge, kommagetrennt. Muss die öffentliche Adresse enthalten, z. B. `https://kernel.example.org` |
| `REGISTRATION_MODE` | empfohlen | `open` (in Compose `closed`) | `closed` sperrt die Selbstregistrierung |
| `DEMO_LOGIN_ENABLED` | empfohlen | `true` | `false` schaltet den Demo-Schnellzugang ab |
| `BOOTSTRAP_ADMIN_EMAIL` | für echte Installation | leer | E-Mail des ersten Administrators. Aktiviert die Ersteinrichtung (siehe [Erster Start](#erster-start-und-ersteinrichtung)) |
| `BOOTSTRAP_ADMIN_PASSWORD` | mit E-Mail | leer | Passwort des ersten Administrators, mindestens 12 Zeichen. Alternativ `BOOTSTRAP_ADMIN_PASSWORD_FILE` mit dem Pfad einer eingebundenen Secret-Datei |
| `BOOTSTRAP_ADMIN_NAME` | nein | `Administrator` | Anzeigename des Administrators |
| `BOOTSTRAP_ORG_NAME` | nein | `My organization` | Name der ersten Organisation (und ihres obersten Kreises) |
| `BOOTSTRAP_GOVERNANCE_MODE` | nein | `consent` | Standard-Governance-Verfahren: `direct`, `approval`, `consent` oder `holacracy` |
| `SEED_DEMO_DATA` | nein | `true` | `false`: ohne `BOOTSTRAP_ADMIN_EMAIL` wird bei leerer Datenbank gar nichts angelegt |
| `APP_ENCRYPTION_KEY` | nein | `JWT_SECRET` | Schlüssel für gespeicherte KI-Zugangsdaten. Ohne Angabe wird `JWT_SECRET` verwendet; wer ihn trennt, kann `JWT_SECRET` rotieren, ohne gespeicherte Zugangsdaten zu verlieren |
| `APP_NAME` | nein | `scch/kernel` | Anzeigename in API-Titel und Meldungen |
| `DEBUG` | nein | `false` | `true` erhöht die Log-Ausführlichkeit |
| `DATABASE_SCHEMA` | nein | Standard-Schema | Schema für die Migrationen, falls nicht `public` |
| `TRUSTED_PROXY_HOPS` | nein | `0` | Anzahl vertrauenswürdiger Reverse Proxies vor dem Backend (für die Erkennung der Client-Adresse bei der Anfragebegrenzung) |
| `RATE_LIMIT_STORAGE_URI` | nein | `memory://` | Speicher der Anfragebegrenzung. Bei mehr als einer Backend-Instanz einen gemeinsamen Speicher (z. B. Redis) angeben |
| `HOST`, `PORT` | nein | `0.0.0.0`, `8080` | Bindung des Backends im Container |

Geheimnisse gehören in eine `.env`-Datei, in ein Secret-Management oder in die Umgebung der Laufzeitplattform, nie in Git.

## Erster Start und Ersteinrichtung

Beim Start prüft das Backend, ob schon eine Organisation existiert. Ist die Datenbank leer, gibt es drei Wege:

| Konfiguration | Ergebnis beim ersten Start |
|---------------|----------------------------|
| `BOOTSTRAP_ADMIN_EMAIL` und Passwort gesetzt | **Echte Installation:** eine leere Organisation (`BOOTSTRAP_ORG_NAME`) mit einem obersten Kreis und genau einem Administrator. Keine Demodaten |
| nichts gesetzt | **Demo:** klar gekennzeichnete Demoorganisation mit 12 Personen und 18 Rollen. Die Demokonten teilen ein in der Anwendung dokumentiertes Passwort |
| nichts gesetzt und `SEED_DEMO_DATA=false` | es wird nichts angelegt (Warnung im Log) |

Beispiel für eine echte Installation, in der `.env` neben `docker-compose.yml`:

```dotenv
BOOTSTRAP_ADMIN_EMAIL=admin@example.org
BOOTSTRAP_ADMIN_PASSWORD=<mindestens 12 Zeichen, selbst erzeugen>
BOOTSTRAP_ADMIN_NAME=Vorname Nachname
BOOTSTRAP_ORG_NAME=Meine Organisation
DEMO_LOGIN_ENABLED=false
```

```bash
docker compose up --build -d
docker compose logs backend | grep -i bootstrap   # Bestätigung der Anlage
```

Danach melden Sie sich mit dieser E-Mail-Adresse und dem Passwort an und legen unter Administration weitere Personen an.

Regeln der Ersteinrichtung:

- Sie wirkt **nur bei leerer Datenbank**. Existiert schon eine Organisation, werden die Variablen ignoriert. Sie können sie nach dem ersten Start bedenkenlos aus der `.env` entfernen; das ist empfehlenswert, damit das Passwort nicht dauerhaft in der Umgebung liegt.
- Das Passwort eines bereits vorhandenen Kontos mit derselben E-Mail wird **nie** überschrieben.
- Unvollständige oder ungültige Angaben (E-Mail ohne Passwort, Passwort unter 12 Zeichen, unbekanntes Governance-Verfahren) lassen das Backend **nicht starten**; die Ursache steht im Log. Es gibt bewusst keinen stillen Rückfall auf Demodaten.
- Mehrere gleichzeitig startende Instanzen legen die Organisation nur einmal an (Sperre in der Datenbank).
- Statt des Passworts im Klartext können Sie `BOOTSTRAP_ADMIN_PASSWORD_FILE` auf eine eingebundene Secret-Datei zeigen lassen (Docker/Kubernetes-Secrets).

Für jede echte Installation zusätzlich: `DEMO_LOGIN_ENABLED=false` und `REGISTRATION_MODE=closed`.

## Produktivbetrieb hinter einem Reverse Proxy (HTTPS)

Der mitgelieferte nginx im Frontend-Container spricht nur HTTP. Für den Produktivbetrieb stellen Sie einen Reverse Proxy (nginx, Traefik, Caddy, Load Balancer) davor, der HTTPS terminiert und an Port 8080 des Hosts weiterreicht.

1. In `docker-compose.yml` den Port auf die lokale Schnittstelle begrenzen, damit nur der Proxy zugreifen kann:
   ```yaml
   frontend:
     ports:
       - "127.0.0.1:8080:80"
   ```
2. In der `.env` die öffentliche Adresse eintragen:
   ```dotenv
   CORS_ORIGINS=https://kernel.example.org
   TRUSTED_PROXY_HOPS=1
   ```
3. Der Proxy muss `Host`, `X-Forwarded-For` und `X-Forwarded-Proto` weitergeben.

Beispiel für nginx als vorgeschalteter Proxy:

```nginx
server {
  listen 443 ssl http2;
  server_name kernel.example.org;

  ssl_certificate     /etc/ssl/kernel/fullchain.pem;
  ssl_certificate_key /etc/ssl/kernel/privkey.pem;

  client_max_body_size 25m;

  location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
  }
}

server {
  listen 80;
  server_name kernel.example.org;
  return 301 https://$host$request_uri;
}
```

## Datenbank und Migrationen

- Das Schema liegt als versionierte SQL-Dateien in `backend/migrations/` (`V001__...sql` und folgende).
- Das Backend wendet beim Start alle noch nicht angewendeten Migrationen an. Schlägt eine Migration fehl, startet das Backend nicht; der Fehler steht in `docker compose logs backend`.
- Migrationen sind additiv und gelten für jede Installation, auch für bestehende Daten.
- Bei mehreren Backend-Instanzen starten Sie zuerst eine Instanz, warten auf `/ready` und skalieren erst dann.
- Die Daten liegen im benannten Volume `pgdata`. `docker compose down` behält es, `docker compose down -v` löscht es unwiderruflich.

## Updates einspielen

```bash
git pull
docker compose up --build -d
docker compose logs -f backend   # Migrationen und Start beobachten
curl -f http://localhost:8080/health
```

Vor jedem Update eine Sicherung ziehen (siehe nächster Abschnitt). Für ein Zurücksetzen auf die vorige Version: Code auf den früheren Stand bringen, neu bauen und die Datenbank aus der Sicherung wiederherstellen, da Migrationen nicht automatisch zurückgenommen werden.

## Sicherung und Wiederherstellung

Alle Daten liegen in PostgreSQL.

```bash
# Sicherung (täglich empfohlen)
docker compose exec -T db pg_dump -U circleos -d circleos --format=custom > kernel-$(date +%F).dump

# Wiederherstellung
docker compose stop backend
docker compose exec -T db pg_restore -U circleos -d circleos --clean --if-exists < kernel-2026-01-31.dump
docker compose start backend
```

Benutzer und Datenbank heißen in `docker-compose.yml` weiterhin `circleos`; das ist ein technischer Bezeichner und verändert die Anwendung nicht. Bewahren Sie Sicherungen getrennt vom Server auf und testen Sie die Wiederherstellung regelmäßig. Zusätzlich bietet die Administration einen JSON-Export der Organisationsdaten.

## Überwachung

| Endpunkt | Zweck | Prüft die Datenbank |
|----------|-------|---------------------|
| `GET /health` | Liveness: der Prozess läuft | nein |
| `GET /ready` | Readiness: bereit für Anfragen | ja |

- `/health` ist auch über das Frontend erreichbar (`http://<host>:8080/health`); `/ready` erreichen Sie nur direkt am Backend-Container.
- Compose prüft das Backend selbst per Healthcheck; das Frontend startet erst, wenn das Backend gesund ist.
- Jede Antwort trägt einen `X-Request-ID`-Header. Dieselbe Kennung steht in den Backend-Logs und erlaubt, einen Fehler von der Fehlermeldung bis zur Log-Zeile zu verfolgen.
- Logs: `docker compose logs -f backend`.
- Fehlerantworten haben immer die Form `{ "error": { "code", "message", "field", "details" } }`.

## Sicherheits-Checkliste

- [ ] `JWT_SECRET` und `POSTGRES_PASSWORD` sind zufällig, lang und nicht im Repository
- [ ] `ENVIRONMENT=prod` (in `docker-compose.yml` gesetzt)
- [ ] HTTPS am Reverse Proxy, Port 8080 nur lokal gebunden
- [ ] `CORS_ORIGINS` enthält nur die echte Adresse
- [ ] `REGISTRATION_MODE=closed`
- [ ] `DEMO_LOGIN_ENABLED=false`
- [ ] Ersteinrichtung mit `BOOTSTRAP_ADMIN_*` statt Demodaten; die Variablen danach aus der Umgebung entfernt
- [ ] Datenbank-Port 5432 ist nicht veröffentlicht (im mitgelieferten Compose-File ist er es nicht; `docker-compose.dev.yml` nie im Betrieb verwenden)
- [ ] `TRUSTED_PROXY_HOPS` passt zur Anzahl der Proxies
- [ ] Sicherungen laufen und eine Wiederherstellung wurde getestet
- [ ] Images werden regelmäßig neu gebaut, um Sicherheitsupdates der Basis-Images zu erhalten

Das Backend setzt von sich aus Sicherheits-Header (u. a. `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, HSTS außerhalb von `local`) und begrenzt Anfragen pro Client. Die Sitzungen sind zustandslose JWTs; eine serverseitige Sperrliste gibt es noch nicht, ein Widerruf erfolgt daher durch Wechsel von `JWT_SECRET`.

## Fehlersuche

| Symptom | Ursache und Lösung |
|---------|-------------------|
| `required variable JWT_SECRET is missing a value` oder `POSTGRES_PASSWORD ... is not set` | Es gibt keine `.env` neben `docker-compose.yml`, oder die beiden Zeilen sind leer. `sh scripts/init-env.sh` (Windows: `scripts\init-env.ps1`) ausführen oder die Werte von Hand eintragen. Die Datei muss `.env` heißen (nicht `.env.example`, nicht `.env.txt`) und im selben Ordner wie `docker-compose.yml` liegen; `docker compose` im Projektordner aufrufen |
| Backend startet nicht, Log zeigt Migrationsfehler | Fehlermeldung in `docker compose logs backend` lesen; Datenbank nicht von Hand ändern |
| Backend startet nicht, Log nennt `BOOTSTRAP_...` | Ersteinrichtung unvollständig oder ungültig (E-Mail, Passwort mindestens 12 Zeichen, Governance-Verfahren). Wert korrigieren und neu starten |
| Anmeldung mit den Bootstrap-Daten klappt nicht | Es existierte schon eine Organisation oder ein Konto mit dieser E-Mail; dann wurden die Variablen ignoriert bzw. das Passwort nicht geändert. Im Log nach `Bootstrap` suchen |
| Backend kann die Datenbank nicht erreichen | `POSTGRES_PASSWORD` passt nicht zum bestehenden Volume, oder `db` ist noch nicht gesund (`docker compose ps`) |
| Anmeldung im Browser schlägt mit CORS-Fehler fehl | `CORS_ORIGINS` enthält nicht exakt die Adresse in der Browserzeile (Schema, Host, Port) |
| Nach Update bei allen Nutzern abgemeldet | `JWT_SECRET` wurde geändert |
| `/api/docs` liefert 404 | gewollt bei `ENVIRONMENT=prod` |
| Fehler 429 | Anfragebegrenzung; bei Proxy-Betrieb `TRUSTED_PROXY_HOPS` prüfen, sonst zählen alle Nutzer unter der Proxy-Adresse zusammen |
| 502 vom Frontend | Backend läuft nicht oder ist nicht gesund: `docker compose logs backend` |

## Entwicklung mit Visual Studio Code

Im Ordner `.vscode/` liegt eine fertige Konfiguration. Backend (FastAPI, Port 8000) und Frontend (Vite, Port 3000) starten und debuggen Sie damit mit einem Klick. Nur die Datenbank läuft dabei in Docker.

### Voraussetzungen

- Visual Studio Code mit den empfohlenen Erweiterungen (VS Code schlägt sie beim Öffnen des Ordners vor): Python, Python Debugger, ESLint, Docker, Tailwind CSS IntelliSense
- Python 3.12, Node.js 22, Docker (nur für die Datenbank)
- Google Chrome (für das Debuggen des Frontends; für Edge in `.vscode/launch.json` die Aktion `debugWithChrome` durch `debugWithEdge` ersetzen)

### Einmalige Einrichtung

1. Ordner in VS Code öffnen (der Projektordner, der `backend/` und `frontend/` enthält).
2. `.env` anlegen: `sh scripts/init-env.sh` (Windows: `powershell -ExecutionPolicy Bypass -File scripts\init-env.ps1`). Das Skript trägt auch die Zeile `DATABASE_URL=postgresql://circleos:<passwort>@localhost:5432/circleos` ein, die das lokal gestartete Backend braucht.
   - Haben Sie schon eine `.env` aus dem Docker-Schnellstart, ergänzen Sie diese Zeile von Hand mit Ihrem `POSTGRES_PASSWORD`.
3. Menü **Terminal → Aufgabe ausführen → `setup: everything`**. Das legt im Projektordner das Python-Environment `.venv` an, installiert die Python-Pakete und führt `npm install` im Ordner `frontend/` aus.
4. Falls VS Code nicht von selbst den Interpreter `.venv` wählt: **Strg+Umschalt+P → Python: Select Interpreter → `.venv`**.

### Starten

**F5** (Ansicht *Ausführen und Debuggen*) mit der Konfiguration **`scch/kernel: Backend + Frontend`**:

1. Die Aufgabe `db: start` startet PostgreSQL in Docker und wartet, bis die Datenbank bereit ist.
2. Das Backend startet unter <http://127.0.0.1:8000> mit automatischem Neuladen bei Codeänderungen; die Migrationen laufen beim Start. API-Dokumentation: <http://127.0.0.1:8000/api/docs>.
3. Das Frontend startet unter <http://localhost:3000>, Chrome öffnet sich mit angehängtem Debugger. Anfragen an `/api/...` leitet Vite an das Backend weiter, wie es nginx im Docker-Betrieb tut.

Breakpoints funktionieren in Python- und in TypeScript-Dateien. Mit **Umschalt+F5** beenden Sie beide Teile. Die Datenbank läuft weiter; stoppen können Sie sie mit der Aufgabe `db: stop`.

Einzeln starten Sie jeweils nur eine der beiden Konfigurationen **Backend (FastAPI)** oder **Frontend (Vite + Chrome)** aus der Auswahlliste neben dem grünen Pfeil.

### Ersteinrichtung und Anmeldung

Die Datenbank ist beim ersten Start leer. Es gilt dieselbe Logik wie im Docker-Betrieb (siehe [Erster Start und Ersteinrichtung](#erster-start-und-ersteinrichtung)): Mit `BOOTSTRAP_ADMIN_EMAIL` und Passwort in der `.env` entsteht ein leerer Administrator-Zugang, ohne diese Angaben die Demoorganisation mit Schnellanmeldung.

### Tests

- Aufgabe `test: backend (pytest)` (ohne Datenbank, Tests mit Marker `integration` ausgenommen) und `test: frontend (vitest)`, oder die Testansicht von VS Code für Python.
- Auf der Kommandozeile: `cd backend && ../.venv/bin/python -m pytest -m "not integration"` und `cd frontend && npx vitest run`.

### Ohne Docker-Datenbank

Haben Sie eine eigene PostgreSQL-Datenbank (Version 16 empfohlen), tragen Sie deren Adresse als `DATABASE_URL` in die `.env` ein und entfernen in `.vscode/launch.json` aus der Konfiguration *Backend (FastAPI)* die Zeile `preLaunchTask`.

### Fehlersuche in VS Code

| Symptom | Ursache und Lösung |
|---------|-------------------|
| Die Konfiguration meldet, `.env` fehle | `.env` anlegen (Schritt 2 der Einrichtung) |
| `db: start` schlägt fehl, Docker nicht erreichbar | Docker Desktop bzw. den Docker-Dienst starten |
| Port 5432 ist belegt | Eine lokale PostgreSQL-Installation läuft bereits. Stoppen Sie sie oder verwenden Sie sie mit eigener `DATABASE_URL` (siehe oben) |
| Backend läuft, aber `/ready` meldet 503 und es gibt keine Tabellen | In der `.env` fehlt `DATABASE_URL` (siehe Einrichtung, Schritt 2) |
| `No module named uvicorn` | Falscher Python-Interpreter. *Python: Select Interpreter* und `.venv` wählen, notfalls die Aufgabe `setup: backend (venv + packages)` erneut ausführen |
| Port 8000 oder 3000 ist belegt | Das andere Programm beenden. Für das Frontend startet Vite bewusst nicht auf einem anderen Port, damit der Debugger die richtige Adresse trifft |
| Anmeldung im Frontend schlägt mit Netzwerkfehler fehl | Läuft das Backend (Port 8000)? Das Frontend muss über die Konfiguration aus `.vscode/launch.json` gestartet werden, nur dann ist der Proxy aktiv (`DEV_API_TARGET`). Ein manuelles `npm run dev` ohne diese Variablen erreicht das Backend nicht |
| Die Docker-Variante läuft parallel | Beide können gleichzeitig laufen (Docker nutzt Port 8080, VS Code 8000 und 3000), teilen sich aber nicht die Datenbank, sofern Sie den Compose-Stack nicht neu mit `docker-compose.dev.yml` gestartet haben |
