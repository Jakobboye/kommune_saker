# Kommune-saker — implementeringsplan

## Problem og mål

Lage en lokal web-app som gir oversikt over kommende møter i Nesodden kommunes
formannskap og kommunestyre (og lar brukeren velge andre utvalg), viser sakslisten,
genererer kildeforankrede sammendrag og holder orden på endringer og vedtak etter at
et møte først er hentet inn.

Planlagt primærdrift er som Home Assistant-app/add-on med Ingress, med vanlig
lokal Python-/Docker-app som alternativ. Dette erstatter GitHub Pages som
primærplattform: Pages er statisk og passer ikke til en lokal modell, sikker
modelltilkobling eller lokal lagring.

## Avklarte krav

- Brukeren er foreløpig bare eieren; løsningen skal ikke publiseres offentlig.
- Brukeren kan velge utvalg. Defaultvisning er Formannskapet og Kommunestyret.
- Bare kommende møter hentes som nye objekter.
- Allerede innhentede møter beholdes lokalt, og kan oppdateres med status,
  protokoll og vedtak etter møtet.
- AI genererer en kort møteoversikt, fremhever viktige saker, oppsummerer hver sak
  i 1–3 setninger, viser økonomiske konsekvenser når det står i kildene, og
  forklarer endringer siden tidligere behandling.
- Sammendrag vises direkte, merkes som AI-generert og inneholder kildelenker.
- Agenten skal bare kjøre når brukeren ber om det.
- En påminnelse skal være synlig i appen når den åpnes fra syv dager før et møte.
- Ingen faste varsler eller e-postsendere i MVP.
- Modell og dokumentdata skal fortrinnsvis forbli lokalt. Ollama er
  anbefalt adapter, men modellen velges etter en norsk kvalitets-/ytelsestest.
  Modellen kjøres på separat lokal mini-PC/NAS når tilgjengelig, ellers på en
  kraftig Windows-maskin. Home Assistant-verten antas ikke å være GPU-maskin.
- Bare metadata, tekstutdrag og sammendrag lagres lokalt. Originale dokumenter
  slettes etter tekstuttrekk, dersom de må lastes ned midlertidig.

## Kartlegging

### Kildesystemet

Nesodden bruker Elements Publikum:

- Portal:
  `https://prod02.elementscloud.no/publikum/944383565_PROD-944383565/Dmb`
- Tenant-header: `tenant: 944383565_PROD-944383565`
- Årsvise møter:
  `GET /publikum/api/PredefinedQuery/DmbMeetings?year={år}`
- Ett møte:
  `GET /publikum/api/Meetings/{møteId}`
- Sakslisten for møtet:
  `GET /publikum/api/DmbHandlings/GetByMeetingId/{møteId}`
- En sak med dokument- og journalpostmetadata:
  `GET /publikum/api/DmbHandlings/{sakId}`

Denne flyten er verifisert mot nåværende portalen. 2027-møtene er allerede
tilgjengelige, og for eksempel et kommunestyremøte har komplett saksmetadata.

Viktig kildebegrensning: `robots.txt` på Elements-vertssystemet har
`Disallow: /` for alle roboter. Derfor skal MVP ikke ha automatisk scraping eller
planlagte kildesynkroniseringer. All innhenting skjer eksplisitt etter en
brukerhandling, med lav frekvens, tydelig `User-Agent`, sekvensielle kall, cache
og kun offentlige data. Før eventuell bred publisering eller automatisering må
avtale/avklaring med Nesodden kommune dokumenteres.

### Lignende løsninger

1. **Kommunelys** — en uoffisiell løsning for Steinkjer:
   `https://github.com/Kommunelys/website`
   - Bruker samme type Elements JSON-API og dokumentlenker.
   - Har Python-basert innhenting, PostgreSQL/Supabase, AI-analyse, statistikk og
     statisk bygg.
   - Har god dokumentasjon av Elements-datamodellen og viser at denne tilnærmingen
     er gjennomførbar.
   - Begrenser seg til Steinkjer og løser en mye bredere offentlig publikasjon.
   - Samme `robots.txt`-problem er registrert som et åpent drifts-/rettighetsspørsmål.

2. **Møteblikk** — app for offentlig møtedata fra Buskerud fylkeskommune:
   `https://github.com/monsivar/moteblikk`
   - Relevant for statisk møtevisning, søk, sakskart og lenker til protokoller.
   - Bruker et ferdig produksjonssnapshot og er mindre relevant for lokal,
     kontinuerlig Nesodden-data og AI-tekst.

3. **Elements Publikum** er selv en komplett kildeløsning, men den viser
   rå møte-/sakstruktur uten temaoppfølging, agent, endringsspor eller kort
   oppsummering. Vår app skal derfor være en enkel arbeidsflate oppå portalen,
   ikke en ny kilde.

## Foreslått løsning

### Arkitektur

```text
Home Assistant Ingress (anbefalt)
             |
   statisk, no-build-webflate
             |
       FastAPI-backend
      /      |       \
  SQLite   Elements   Ollama
  lokalt    API       lokalt
      \      |       /
 tekst, sammendrag, endringslogg
```

Alternativt kan backend og webflate kjøres med `docker compose` uten Home
Assistant. Kjerneappen skal ikke avhenge av Home Assistant. HA blir en
distribusjonspakke rundt samme container, med Ingress for lokal innlogging og
ingen åpen nettverksport.

GitHub Pages kan eventuelt brukes senere til dokumentasjon eller en anonym demo,
men ikke til primærappen, siden en lokal SQLite-database, private modeller og
modellnøkler/tilkoblinger ikke kan driftes sikkert fra en statisk side.

Runtime-grensesnittet er bevisst no-build (HTML/CSS/ES-moduler) for å holde
installasjonen på Python-only. En uverifisert React/Vite-skall er ikke
runtime-versjonen fordi Node/npm ikke finnes i miljøet.

### Komponenter

- **Webflate:** statisk HTML/CSS/JavaScript, servert av FastAPI. Mobiltilpasset
  møteoversikt, filter for utvalg/tema, saksliste, sammendrag, samtale/agentpane
  og påminnelse uten separat Node-byggesteg.
- **Backend:** Python + FastAPI. Eksponerer lokale API-er, validerer inngående
  kommandoer og styrer datatilgang. Flask er unødvendig siden prosjektet er tomt.
- **Data:** SQLite i en persistent volum/mappe (`/data`). En migrasjonsmekanisme
  etableres fra start.
- **Elements-adapter:** isolerer API-adresser, tenant, mapping, retrygrense,
  caching og håndtering av ugyldige/HTML-svar.
- **Dokumentpipeline:** henter bare publiserte dokumenter, validerer MIME-type,
  trekker tekst ut fra PDF/DOCX/tekst, fjerner originalen og lagrer avsnitt med
  dokument-/sidekobling. Skjermede saksvarianter ignoreres.
- **LLM-adapter:** OpenAI-kompatibel klient mot Ollama eller annen lokal tjeneste.
  Oppsummere og agentchat går gjennom samme grensesnitt.
- **Agent:** avgrenset tool/router-lag som kan lese lagrede møter, starte en
  eksplisitt synkronisering, hente/uttrekke tekst og generere sammendrag. Den får
  ikke ubegrenset shell-, database- eller nettverkstilgang.
- **Home Assistant-pakking:** add-on med ingress på intern port, persistent `/data`,
  konfigurasjon for Ollama-URL/modell og HA-styrt autentisering. Modellen bør
  normalt kjøres på en separat mini-PC eller kraftig lokal maskin, ikke antas å
  passe på alle HA-verter.

### Datamodell

Kjerne-tabeller:

1. `boards`: utvalg-ID, navn og kortkode.
2. `meetings`: Elements-ID, utvalg, tid, sted, status, første/siste synk, hash.
3. `cases`: behandlings-ID, møte, saksnummer, type, tittel, sortering,
   publiserings-/skjermingsstatus og hash.
4. `documents`: dokument-ID, sak/møte, type, offentlig status, MIME-type,
   original-URL og innholds-hash.
5. `document_chunks`: tekstutdrag, dokumentreferanse og side/kapittel.
6. `summaries`: type, møte/sak, modell, prompt-versjon, versjonsnummer,
   strukturert JSON, tydelig AI-merke og tidspunkt.
7. `changes`: gammel/ny hash eller feltverdi, oppdaget tidspunkt og beskrivelse.
8. `followed_topics`: brukerdefinerte termer/tema.
9. `reminders`: møte-ID, tidspunkt for syv-dagers-vinduet og vist-status.

Ingen personopplysninger fra medlemmersider eller saksbehandlerdata lagres med
mindre det senere blir et uttrykkelig krav.

### Innhenting

- «Oppdater møter»-knappen henter valgte år og utvalg.
- Bare nye møter med start i fremtiden opprettes.
- Allerede lagrede møter får oppdatert status, dokumenter og vedtak.
- Oppdatering hentes sekvensielt med begrenset rate, kort timeout og eksplisitt
  feilvisning. Ingen stille fallback.
- API-resultater normaliseres og caches. Ingen kall mot liveportal i vanlige
  listevisninger.
- Dokumentsynk skjer først når brukeren åpner «Analyser møte» eller ber agenten om
  en oppdatering.
- Skjermede data og ikke-publiserte dokumenter behandles aldri.

### AI og sammendragsformat

Sammendraget bygges kun fra uttrukket tekst og fakta fra lagrede API-felter. Hver
sak gir et strukturert objekt, for eksempel:

- saknummer og Elements-ID
- emne
- kort sammendrag
- foreslått/registrert vedtak
- økonomiske konsekvenser (`null` dersom ikke eksplisitt i kilden)
- endring siden forrige behandling (`null` dersom ikke dokumentert)
- betydning/prioritet (med kort begrunnelse)
- kildedokumenter og sidereferanser
- usikkerhet/advarsler

Agenten får ikke lov til å fylle ukjente felt med gjetninger. Output valideres mot
et schema før det lagres eller vises. Prompten instruerer om nøytral norsk,
bevaring av tall/datoer, forskjell mellom forslag og vedtak, og tydelig tekst når
dokumentgrunnlaget er ufullstendig.

For møteoversikten settes sakene sammen til:

1. 3–6 punkt med helhetlig oversikt.
2. Liste over mest betydningsfulle saker.
3. Kort saksliste med 1–3 setninger per sak.
4. Kilde-/usikkerhetsnotater.

Ollama er anbefalt grensesnitt. Før modellen låses velges 2–3 lokalmodellvarianter
etter test mot et lite, manuelt opprettet fasitsett med norske saksdokumenter.
Vurdering: faktafeil, viktig informasjonsmangel, kildehenvisning, JSON-format og
tid/minnebruk. Dette er mer verdt enn å velge modellnavn bare fra rangeringer.

### Varsling

Varsel skjer lokalt ved oppstart og ved åpning av oversikten:

- finn lagrede møter i intervallet fra nå til sju dager,
- vis én tydelig påminnelse per møte,
- lagre at varselet er vist/dismissed, men ikke skjul nye endringer i møtet,
- ingen bakgrunns-scraping og ingen push/e-post i MVP.

Når appen kjøres som HA add-on kan neste fase tilby en HA Persistent Notification
gjennom en eksplisitt innsjekkbar integrasjon. MVP trenger ikke dette for å
oppfylle kravet «neste gang appen åpnes».

## Gjennomføringsfaser

### Fase 0 — kildegrunnlag og prototype

- Opprett full observability/testoppsett.
- Lag en håndfull fixturefiler fra verifiserte, åpne JSON-svar.
- Implementer Elements-adapter for møteår, møtedetalj, sakslisten og sakdetalj.
- Definer typer, validering, rate-limit, cache, timeout og feilmeldinger.
- Test manuelt med Nsoddens tenant.
- Dokumenter retningslinje for kildesynkronisering og skjermet innhold.

**Utgangskriterium:** et manuelt CLI-kall lagrer kommende møter og saksmetadata i
en lokal testdatabase uten å laste dokumenter, og testene bruker fixtures.

### Fase 1 — lokal møteoversikt

- Opprett FastAPI, SQLite og migrasjoner.
- Opprett statisk, mobiltilpasset møteoversikt med kommende møter.
- Velg utvalg og år; legg til søk/tema- og tekstfiltrering.
- Vis møte, sted, tid, sakstype, saksnummer, status og original lenke.
- Behold møter som allerede er hentet, og marker avsluttede møter.
- Vis feil og siste synkronisering uten å foregi at data er oppdaterte.
- Implementer syv-dagersvarsel ved åpning av appen.

**Utgangskriterium:** brukeren kan oppdatere manuelt, finne et møte, se sakene og
åpne kildene uten nettleserautomatisering.

### Fase 2 — dokumentuttrekk og sammendrag

- Hent bare publiserte dokumentmetadata og godkjente dokumenttyper.
- Utrekk fra PDF og Word med dokument-/sidereferanser; OCR merkes som senere
  forbedring.
- Lag eksempel-sammendrag med strukturert outputvalidering.
- Vis AI-merke, modellnavn, dato, kilder, usikkerheter og «regenerer»-handling.
- Beregn innholdshash og opprett ny oppsummeringsversjon kun ved endring.

**Utgangskriterium:** et valgt møte kan analyseres lokalt, originalene slettes
etter bruk, og alle sakspåstander kan spores til dokument eller portaldata.

### Fase 3 — agent og temaoppfølging

- Implementer agentpane i appen.
- Tilgjengelige verktøy begrenses til: list/filter møter, vis sak, oppdater
  manuelt, analyser møte/sak, sammenlign versjoner og temaoppfølging.
- Lag strukturerte spørsmålsbegrensninger og eksplisitte bekreftelser før
  nettverkskall.
- Lag temaer med fritekstsøk, utvalg- og møtekriterier.
- Vis endringer siden første innhenting/siste sammendrag.

**Utgangskriterium:** brukeren kan spørre «Hva bør jeg merke meg før neste
kommunestyremøte?», få svar med kilder og åpne dokumentene for kontroll.

### Fase 4 — etter-møte og vedtak

- Oppdater tidligere innhentede møter manuelt.
- Lag vedtaksstatus, endret protokollstatus og nye møtedokumenter.
- Vis forskjell mellom innkalling, anbefaling og faktisk vedtak.
- Behold alle lokalt innhentede møter; ingen automatisk sletting i MVP.

**Utgangskriterium:** et gammelt, lokalt lagret møte kan oppdateres til å vise
protokoll/vedtak uten å importere hele historikken.

### Fase 5 — Home Assistant-app og drift

- Dockeriser appen med entydig ikke-root-bruker, helseendepunkt og persistens.
- Legg til Home Assistant add-on metadata, Ingress, interne nettverksgrenser og
  konfigurering av Ollama-URL/modell/datamappe.
- Dokumenter lokal Docker Compose-alternativ.
- Test oppgradering, backup av SQLite og førstegangsoppsett.
- Vurder HA Persistent Notification etter at appvarsel fungerer.

**Utgangskriterium:** add-on kan installeres lokalt, åpnes via HA-sidefeltet, og
fungerer uten åpne porter. Data består gjennom omstart/oppgradering.

### Fase 6 — kvalitet og hardening

- Enhetstester for mapping, dato/tidssone, saksnummer, endringsdeteksjon,
  skjerming og oppsummeringsvalidering.
- Kontrakt/fixturetester for API-formene.
- Komponent-/end-to-end-test av oppdatering, filtre, sammendrag og varsel.
- Prompt-/modellregresjon mot fasitsettet.
- Sikkerhetsgjennomgang: filtyper, størrelse, nettverksmål, lokale rettigheter,
  dokumentopprydding og ingen logging av dokumenttekst.
- README, driftsveiledning, datakilde-/rettighetsnotat og bekjent bugliste.

## Testplan

- Tidsvinduet rundt syv dager bruker `Europe/Oslo`, ikke vertens tidssone.
- Saker med `ProtocolRestricted`, skjermet dokument eller manglende tittel skal
  aldri passere til LLM/dokumentpipeline.
- Endringsdeteksjon skiller på flyttet møte, endret saksliste, nytt dokument og
  publisert vedtak.
- Tom saks-/dokumentliste er gyldig status, ikke feil som erstattes med gamle data.
- HTML fra en feil Elements-URL forkastes eksplisitt.
- AI-json godtas bare med komplett schema; feil vises og lagres ikke som ferdig
  sammendrag.
- Sammendrag må inneholde minst én kilde per sak.
- Test mot dokumenter på norsk med tall, talltabeller, datoer, vedlegg og manglende
  økonomiske konsekvenser.
- CI bruker bare lokale fixtures, aldri Nesoddens portal.

## Viktige valg og risiki

- **Primærplattform:** Home Assistant add-on først; lokal Python eller Docker er
  alternativ driftsform. GitHub Pages er senere, valgfri dokumentasjon/demo.
- **AI:** lokal Ollama som standard, men URL og modell er konfigurerbar.
- **Varsling:** beregnes og vises ved appåpning; ingen e-post eller periodisk jobb.
- **Kildetillatelse:** manuell og brukerinitiert innhenting i MVP. Automatisk
  synkronisering er bevisst blokkert inntil skriftlig avklaring.
- **Portalkontrakt:** Elements-API-et er udokumentert og kan endre seg; adapter,
  fixtures og tydelige kontraktfeil er nødvendig.
- **Dokumentkvalitet:** skannede PDF-er og særnorske tabeller kan kreve OCR; OCR er
  en separat kapabilitet i første realitetsvurdering.
- **Maskinvare:** rask lokal norsk oppsummering krever minst en moderne maskin med
  passende minne/GPU. Modellkjøring bør derfor testes før HA-add-onen låses.
  Bruk en separat lokal mini-PC/NAS eller kraftig Windows-maskin dersom HA-verten
  ikke er tilstrekkelig.
- **Rettslig kildebruk:** appen beholder offentlige kilder med direkte lenker, men
  dokumentmetadata, tekstutdrag, modelloutput og varslingsadferd bør fortsatt
  avklares ved eventuell bruk utenfor eieren.

## Akseptansekriterier for MVP

1. Appen kan kjøre lokalt og vise kommende møter fra valgt Elements-år.
2. Brukeren kan velge Formannskapet, Kommunestyret eller andre tilgjengelige
   utvalg, søke i møter og følge temaer.
3. «Oppdater» er eneste vei til livekall; ingen bakgrunnsprosesser går mot kilden.
4. Sakslisten viser bare offentlige data og lenker tilbake til Elements.
5. Agenten kjører bare etter eksplisitt brukerhandling.
6. Agenten gir møte- og sakssammendrag med kilder, AI-merke og ingen ukjente
   økonomiske felt fylt ut ved gjetning.
7. Allerede innhentede møter beholdes og kan oppdateres etter møtet med status,
   protokoll/vedtak og synlig endringslogg.
8. Appen viser syv-dagerspåminnelse neste gang den åpnes.
9. Originale dokumenter lagres ikke permanent; skjermede dokumenter behandles
   aldri.
10. Prosjektet kan pakkes som lokal Home Assistant-app med persistent data og
    Ingress, uten å legge modellnøkkel i nettleseren.

## Endelige standardvalg etter siste avklaring

Brukeren var ikke tilgjengelig for oppfølgingsvalgene, så disse konservative
standardene er valgt:

- Ingen framtidig automatisert synkronisering. Ved skriftlig avklaring kan dette
  gjenåpnes som eget arbeid; inntil da skal appen bare synke etter brukerklikk.
- Home Assistant-add-on ferdigstilles og dokumenteres som primærplattform.
- Lokal modell kjøres på separat mini-PC/NAS eller kraftig Windows-maskin; HA-verten
  konfigureres mot en tilgjengelig URL.
- Varsel forblir synlig i appen ved åpning 0–7 dager før et møtet. Ingen e-post,
  mobilpush eller automatisk Elements-kall legges inn.

## Gjennomføringsbevis og blokkerte handlinger

- Lokal API/webapp svarte med HTTP 200; 14 lokale tester passerte.
- Pylance-/editorvalidering mot Python 3.12 viste ingen diagnostikk i hovedmodulene.
- Videre liveportal-undersøkelse ble blokkert i henhold til manuell kildestrategi.
- Syntetiske fixturedata i persistent database ble blokkert; UI ble derfor kontrollert
  med tomtilstand og API-kontrakttester.
- Node/npm-installasjon ble blokkert, så runtime er no-build.
- Docker var ikke tilgjengelig, så container-/HA-bygg må verifiseres på HA-/Docker-verten.
- Prosjektopprydding ble blokkert og ikke forsøkt på nytt.

## Gjennomføringstodos

1. `source-adapter`: Verifisere kontrakt og bygge robust Elements-adapter.
2. `local-core`: Bygge FastAPI, SQLite, migrasjoner og lokal møteoversikt.
3. `document-summary`: Lage dokumentuttrekk, kildehenvisning og lokal AI-analyse.
4. `agent-alerts`: Lage avgrenset agent, temaer, endringsvisning og varsel.
5. `ha-package`: Pakke appen som Docker/Home Assistant-app.
6. `quality-docs`: Sikre tester, drift, rettigheter, backup og dokumentasjon.

Avhengigheter: `local-core` bygger på `source-adapter`; `document-summary` bygger
på `local-core`; `agent-alerts` bygger på `document-summary`; `ha-package` bygger
på `local-core`; `quality-docs` følger alle funksjonsfaser.
