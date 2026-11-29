# PowerMeter per Home Assistant

Integrazione custom per leggere la **potenza istantanea**, in watt, di
un asset PowerMeter tramite cloud oppure di un dispositivo tramite la sua API
HTTP locale. Ogni configurazione usa una sola delle due connessioni.

## Installazione

Con HACS, aggiungi questo repository come repository personalizzato di tipo
integrazione e installa PowerMeter. In alternativa copia la cartella
`custom_components/powermeter` nella cartella `custom_components` della
configurazione di Home Assistant. Riavvia Home Assistant dopo l'installazione.

In **Impostazioni > Dispositivi e servizi**, aggiungi l'integrazione
PowerMeter e scegli:

- **Cloud**: inserisci la chiave API **esterna** dell'asset, generata nella
  sezione Home Assistant dell'app PowerMeter. Non usare la chiave interna del
  dispositivo. Il servizio usa sempre `https://api.powermeter.info/getlastdata`.
  Per più asset occorre configurare una voce per ogni chiave.
- **Locale**: inserisci l'URL HTTP del dispositivo, per esempio
  `http://192.168.1.20`. L'endpoint di lettura deve essere disponibile nel
  firmware. Usalo solo su una rete fidata: la connessione non è cifrata.

Seleziona la descrizione visibile del prodotto: le varianti con la stessa
descrizione sono raggruppate. In base alla preview del catalogo vengono mostrati il
totale oppure il totale e F1, F2 e F3 (campi `powera`, `powerb` e `powerc`).
I canali possono rappresentare
linee separate, non necessariamente fasi. Le varianti con e senza batteria
condividono lo stesso modello: attiva **Il dispositivo ha una batteria**
quando presente. Con la connessione locale il sensore usa `vbatt` come
percentuale, limitata a 100; con il cloud usa `charge`. Valori mancanti,
negativi o non validi sono indisponibili; per il cloud anche valori sopra
100 sono indisponibili. Abilita la batteria solo se realmente presente,
perché il cloud può restituire valori sostitutivi per dispositivi senza.

Le configurazioni esistenti conservano la precedente impostazione delle fasi
finché non si seleziona un modello in **Riconfigura**. Cambiare modello può
lasciare le vecchie entità non più usate nel registro come indisponibili.
Ogni canale mancante o non valido è indisponibile senza alterare la potenza
totale; zero rimane un valore valido.

Il polling avviene ogni 30 secondi. Il cloud viene interrogato in modo
serializzato, con almeno due secondi tra richieste e rispetto di `Retry-After`.
Il limite è condiviso fra le voci di questa istanza di Home Assistant; non
coordina altri client o altre istanze.

Una misura è indisponibile se il polling fallisce, mancano potenza o timestamp,
il cloud segnala `olddata`, o il timestamp è più vecchio di cinque minuti o
più avanti di 30 secondi rispetto all'orologio di Home Assistant. Il controllo
avviene a ogni polling: mantieni corretti gli orologi. Il valore zero è valido.
Una risposta cloud vuota non permette di distinguere una chiave revocata
dall'assenza di dati.

Anche le voci cloud già configurate con un altro indirizzo useranno il servizio
ufficiale dopo l'aggiornamento; la chiave deve essere valida per tale servizio.
Per cambiare indirizzo locale o ruotare la chiave, usa **Riconfigura** sulla voce
esistente e inserisci nuovamente la chiave cloud. La nuova connessione deve
identificare lo stesso asset: l'API non fornisce un identificatore con cui
verificarlo. L'integrazione rileva duplicati con lo stesso URL locale o la
stessa chiave cloud, ma non può riconoscere indirizzi alternativi,
chiavi diverse per lo stesso asset o l'accesso allo stesso dispositivo via
cloud e locale. Evita di aggiungerli più volte.

Non vengono esposti energia o altri dati diagnostici, né calcolati flussi o consumi
energetici. I sensori di potenza non distinguono automaticamente produzione e
consumo: assegna un nome coerente con il dispositivo.

La chiave cloud viene inviata nella query, come richiesto dall'API. Proteggi i
log del server e dei proxy che potrebbero registrare l'URL completo; non
condividere chiavi, URL con query, cookie o dati reali nelle segnalazioni.

## Stato

L'integrazione è stata verificata su Home Assistant 2026.11.3 con connessioni
locali (richiede firmware >= 3.8.0) e cloud (tutti i prodotti), anche in assenza di dati.

## Test

I test automatici richiedono Python 3.14 e il pacchetto
`pytest-homeassistant-custom-component`, che installa Home Assistant
2026.10.4. L'integrazione è stata anche provata su Home Assistant 2026.11.3:

```shell
python -m pip install pytest-homeassistant-custom-component==0.13.375
python -m pytest -q tests
```

GitHub Actions esegue i test, hassfest e la validazione HACS a ogni push e pull
request, ogni giorno e su richiesta dalla scheda Actions.

## Licenza

Copyright (C) 2026 PowerMeter srls.

GNU General Public License, versione 3: vedi [LICENSE](LICENSE).
