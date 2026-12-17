# Kommune-saker

Lokal web-app for å holde oversikt over kommende møter, saker og dokumenter i
formannskapet og kommunestyret i Nesodden kommune. Appen kan hente offentlige
Elements-data etter et uttrykkelig brukerklikk, lage kildeforankrede sammendrag
med en lokal modell og vise en sju-dagerspåminnelse når appen åpnes.

## Viktig om datakilden

Kildedata kommer fra Nesodden kommunes offentlige Elements-portal. Portalens
`robots.txt` blokkerer automatiserte roboter. Denne appen har derfor ingen
planlagt scraping: data hentes kun fra knappene **Oppdater møter** og
**Analyser møte**, med sekvensielle kall, cache og 1 sekund mellom kall.
Avklar skriftlig bruk med Nesodden kommune før løsningen automatiseres eller
publiseres bredere.

Ingen skjermede dokumenter behandles. Originale dokumenter lagres ikke
permanent; bare metadata, tekstutdrag, kildelenker og AI-resultater blir i den
lokale SQLite-databasen.

## Kjør lokalt

Krever Python 3.12 eller nyere.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
Copy-Item .env.example .env
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Åpne `http://127.0.0.1:8000`.

Runtime-versjonen er statisk og ligger i `app/static`, slik at grunnappen bare
trenger Python og ikke en separat Node-byggesteg.

## Lokal Ollama-modell

Appen bruker et OpenAI-kompatibelt endepunkt, typisk Ollama:

```powershell
ollama serve
ollama pull qwen3:14b
```

Sett `KOMMUNE_SAKER_AI_PROVIDER=ollama` samt modell og adresse i `.env`.
Modellene må sjekkes mot et lite norsk fasitsett før de brukes til reelle
beslutninger. AI-sammendrag er hjelp til lesing, ikke en erstatning for
originaldokumentene.

Hvis lokal modell kjører i en annen container/maskin, må
`KOMMUNE_SAKER_OLLAMA_BASE_URL` peke dit.

## Alternativ: GitHub Copilot som AI-leverandør

Den lokale standardkonfigurasjonen bruker GitHub Copilot CLI. Installer den og
logg inn med din GitHub-konto:

```powershell
winget install GitHub.Copilot
copilot -p "Bekreft at innloggingen virker"
```

Sett leverandøren i `.env` eller bruk standardverdien:

```text
KOMMUNE_SAKER_AI_PROVIDER=copilot
KOMMUNE_SAKER_COPILOT_COMMAND=copilot
KOMMUNE_SAKER_COPILOT_MODEL=
```

Tom modellverdi bruker kontoen din tilgjengelige standardmodell og unngår at en
modell som ikke er aktivert stopper analysen. Hvis du eksplisitt vil pinne en
modell, bruk modellnavnet som vises i Copilots `/model`-meny. Dersom en pinnet
modell senere er utilgjengelig, prøver appen automatisk én gang uten `--model`.
Appen begrenser også dokumentkonteksten og gjenbruker et lagret sammendrag når
kildehash, modell og promptversjon er uendret. Juster verdiene
`KOMMUNE_SAKER_COPILOT_MAX_CONTEXT_CHARS`,
`KOMMUNE_SAKER_COPILOT_MAX_CHARS_PER_CASE` og
`KOMMUNE_SAKER_COPILOT_MAX_MEETING_CHARS` hvis du vil prioritere enten kostnad
eller mer dokumentgrunnlag.

Appen kjører Copilot ikke-interaktivt, uten å gi den fil-, shell- eller
nettverkstillatelser. Sammendragsgrunnlaget sendes til GitHub/Copilots
modellinfrastruktur. Personlige Copilot-abonnementer kan ha andre
data-/treningsinnstillinger enn Copilot Business/Enterprise, så kontroller
GitHub-kontoens innstillinger før bruk med dokumenter du ikke vil dele.

## Docker Compose

Containerkonfigurasjonen inneholder ikke GitHub Copilot CLI eller din
Copilot-innlogging. Sett `KOMMUNE_SAKER_AI_PROVIDER=ollama` for `app`-tjenesten i
`compose.yaml` dersom du bruker denne driftsformen.

```powershell
docker compose up --build
docker compose exec ollama ollama pull qwen3:14b
```

Appen er da tilgjengelig på `http://127.0.0.1:8000`. Modeller og SQLite-data
ligger i navngitte Docker-volumer.

## Home Assistant add-on

Legg prosjektmappen inn i et lokalt Home Assistant add-on-repositorium. Bygg og
installer appen fra **Innstillinger → Add-ons → Lokal add-on**. Appen åpnes via
Home Assistant Ingress og trenger ingen ekstern port.

Konfigurer:

- `ollama_url`: lokalt OpenAI-kompatibelt endepunkt, tilgjengelig fra HA.
- `model`: modellnavn som allerede er lastet ned i Ollama.

`/data` er persistent. Ha en separat backup av Home Assistant for å ta vare på
SQLite-databasen.

## Bruk

1. Velg år og eventuelt utvalg.
2. Velg AI-agent og modell i **Modell og leverandør**. Valget brukes av både
   møtesammendrag og agent, og lagres lokalt. GitHub Copilot kan stå tomt for
   kontoens standardmodell; for Ollama kan du skrive inn modellnavnet som er
   lastet i det konfigurerte Ollama-endepunktet.
3. Trykk **Oppdater møter**. Oppdateringen henter kommende møter og ferdige møter
   fra de siste 30 dagene, samt deres offentlige sakslistemetadater.
4. Åpne et møte. Tidligere innhentede møter beholdes.
5. Trykk **Analyser møte** for å hente publiserte dokumenter, trekke ut tekst,
   slette originalen fra arbeidsminnet og generere et lokalt sammendrag.
6. Kontroller sammendraget mot kildelenkene.
7. Legg til temaer for å finne møter og saker på fritekst.

Varsler vises i appen neste gang den åpnes når et innhentet møte er mindre enn
syv dager unna.

## Test

```powershell
python -m pytest -q
```

Testene bruker lokale fixtures og MockTransport. De går ikke mot Nesodden-portalen.

## Struktur

```text
app/
  elements.py   # strict Elements API client
  sync.py       # user-initiated import and refresh
  documents.py  # public-document policy and text extraction
  summary.py    # local model adapter and validated summaries
  db.py         # SQLite persistence
  static/       # no-build web UI
tests/          # fixture- and unit tests
```

## Kjente begrensninger

- Elements API-et er udokumentert og kan endre seg.
- OCR for skannede dokumenter er ikke med i MVP.
- Bildevedlegg (PNG/JPEG og lignende) lagres foreløpig bare som metadata og
  hoppes over ved tekstuttrekk; de stopper ikke analysen av øvrige dokumenter.
- Modellhastighet avhenger av lokal CPU/GPU og valgt modell.
- Modellsvaret kan være ufullstendig og må kontrolleres mot originalkildene.
- Ikke bruk appen til automatisk kildesynk uten avtale med datakilden.

