# Änderungsprotokoll

## 0.4.2

- Messintervall im Normalbetrieb einstellbar (10 s bis 60 min): neue Entität „Messintervall“ und Auswahl im Panel unter „Verbindung“. Wird in den Integrationsoptionen gespeichert und sofort angewendet.
- Behoben: Das Panel aktualisierte sich nicht mehr, nachdem z. B. „Details & Verlauf“ geöffnet wurde, weil der Fokus auf dem Knopf blieb. Jetzt pausiert die Live-Anzeige nur, solange eine Auswahlliste offen ist.
- Die Verlaufskurven laden bei jedem neuen pH-Wert neu, nicht nur einmal pro Minute. „Letzte Cloud-Abfrage“ zeigt die tatsächliche letzte Abfrage.

## 0.4.1

- Behoben: Der Kalibrierbefehl wurde von der Cloud mit HTTP 400 abgelehnt. Die Datenpunkte gehen jetzt im Gizwits-Format `{"attrs": {...}}` an `/app/control`, wie bei Jebao Studio.
- Cloud-Fehler nennen zusätzlich den Gizwits-Fehlercode und -text (gemeinsames Modul `gizwits_cloud.py`, identisch mit Jebao Studio).
- Stabilitätsprüfung wertet einen Messwert erst, wenn der Q2 seit dem Start mindestens eine neue Meldung an die Cloud geschickt hat. Ein alter Cloud-Wert von vor dem Eintauchen in den Puffer kann so nicht als „stabil“ durchgehen. Das Panel zeigt Anzahl und Alter der Q2-Meldungen.

## 0.4.0

- pH-Kalibrierung mit Stabilitätsprüfung: Der pH-Wert wird alle 5 Sekunden gemessen; der Kalibrierbefehl geht erst an den Q2, wenn der Wert lange genug (Standard 60 s) innerhalb der erlaubten Schwankung (Standard 0,02 pH) bleibt. Ohne stabilen Wert nach 15 Minuten startet keine Kalibrierung.
- Live-Anzeige im Panel mit Status, aktuellem pH, Schwankung, Abstand zum Puffer, Fortschrittsbalken und Messkurve; Warten abbrechbar.
- Neuer Sensor „pH-Kalibrierung“ (Bereit, Wartet auf stabilen Messwert, Kalibriert, Abgeschlossen, Fehler, Abgebrochen) und neue Aktion `caperplus.cancel_ph_calibration`.
- `caperplus.calibrate_ph` hat optionale Felder `wait_for_stable`, `stable_tolerance`, `stable_seconds`, `max_wait_minutes`.
- Behoben: Haken und Pufferauswahl im Kalibrierformular wurden bei jeder Zustandsaktualisierung von Home Assistant zurückgesetzt.
- Cloud-Anfragen laufen über das gemeinsame Modul `gizwits_cloud.py` (identisch mit Jebao Studio). Anmeldung, TLS und Kalibrierbefehl unverändert; neue Tests gegen eine simulierte Cloud.

## 0.3.0

- Gemeinsame Aquarium-Designsprache 0.2.0: Türkis, einheitliche Karten, Typografie, Bedienelemente und Tastaturfokus.
- Hell-/Dunkelmodus folgt Home Assistant beziehungsweise dem Browser in eigenständigen Ansichten.
- Gerätefunktionen, Eingabeentwürfe und vorhandene Funktionssperren bleiben erhalten.


Versionsschema: MAJOR.MINOR.PATCH. Neue Funktionen erhöhen MINOR,
Fehlerkorrekturen PATCH; inkompatible Änderungen erhöhen MAJOR.

## 0.2.2

- TLS-Verbindung zu `api.gizwits.com` mit der dort benötigten Cipher
  `AES128-SHA` ermöglicht; CA- und Hostnamenprüfung bleiben aktiviert.
- TLS-Fehler bei der Anmeldung zeigen zusätzlich den OpenSSL-Fehlergrund.
- Eigenes Aquarium-Logo für Panel und Dokumentation.
- Versionsnummern in Manifest, README, Frontend-URL, Git-Tags und Releases
  vereinheitlicht.
- Prüfung: TLS-Handshake mit CA-Bündel erfolgreich, keine Kontoanmeldung und
  keine Gerätekalibrierung beim Verbindungstest ausgeführt.

## 0.2.1

- Genauere, bereinigte Fehlermeldungen während der Einrichtung.
- Zeitlimit für Login und Messwertabruf auf 30 Sekunden erhöht.

## 0.2.0

- Aquarium-Seitenleiste mit Sensorwerten, Verlaufskurven und Kalibrierungsseite.
- Geräteauswahl, WLAN-Status und mobile Darstellung.

## 0.1.0

- Experimentelle Cloud-Integration für Q2 und pH-Kalibrierungsaktion.
