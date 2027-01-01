# PowerMeter per Home Assistant

Integrazione per leggere la **potenza istantanea**, in watt, di
un dispositivo PowerMeter tramite cloud oppure tramite la sua API
HTTP locale. Ogni configurazione usa una sola delle due connessioni.

## Installazione

1. Installa l'integrazione da HACS cercando `PowerMeter` e poi riavvia Home Assistant.
2. Apri **Impostazioni > Dispositivi e servizi** e seleziona **Aggiungi integrazione**.
3. Scegli **PowerMeter**.
4. Nel primo menu decidi come collegarti al tuo dispositivo:
   - **Cloud**: usa la chiave API generata nell'app PowerMeter.
   - **Locale**: usa l'URL HTTP del dispositivo, ad esempio `http://192.168.1.20`.
5. Se hai un contatore di consumo e uno di produzione, scegli **SmartKit** nel menu del prodotto. In questo modo l'integrazione crea un dispositivo virtuale che unisce i due asset.
6. Inserisci le chiavi API di **HOME** e **GREEN**. Se hai solo un dispositivo, usa la configurazione normale senza SmartKit.
7. Scegli **monofase** o **trifase** in base alla tua installazione.
8. Controlla la voce **Il dispositivo ha una batteria** solo se il tuo modello ne è davvero dotato. Le immagini sotto ti aiutano a scegliere correttamente:

Nessuna batteria:
![Nessuna batteria: lascia la casella spenta se il dispositivo non ha batteria](images/no_battery.png)

Con batteria:
![Con batteria: attiva la casella solo se il dispositivo è dotato di batteria](images/has_battery.png)

9. Salva la configurazione. Home Assistant crea i sensori del tuo impianto e puoi usarli subito nelle automazioni, nelle viste e nei dashboard.

Per la maggior parte delle installazioni domestiche, la scelta corretta è **monofase**. Se il tuo impianto è configurato con tre fasi, usa **trifase**. Se non sei sicuro, controlla la configurazione del tuo impianto oppure il modello del dispositivo PowerMeter.

Se stai usando SmartKit (ha un dispositivo **HOME** e uno **GREEN**), i dati dei due dispositivi vengono uniti in modo semplice: da un lato il consumo e dall'altro la produzione. In questo modo puoi vedere subito i valori principali del tuo impianto senza doverli mettere insieme manualmente.

## Stato

L'integrazione è stata verificata su Home Assistant 2026.11.3 con connessioni
locali (richiede firmware >= 3.8.0) e cloud (tutti i prodotti), anche in assenza di dati.

## Test

I test automatici richiedono Python 3.14 e il pacchetto
`pytest-homeassistant-custom-component`, che installa Home Assistant
2026.10.4. L'integrazione è stata anche provata su Home Assistant 2026.11.3:

```shell
python -m pip install pytest-homeassistant-custom-component==0.13.375 habluetooth==9.0.0
python -m pytest -q tests
```

GitHub Actions esegue i test, hassfest e la validazione HACS a ogni push e pull
request, ogni giorno e su richiesta dalla scheda Actions.

## Licenza

Copyright (C) 2026 PowerMeter srls.

GNU General Public License, versione 3: vedi [LICENSE](LICENSE).
