# CaperPlus 0.4.0: pH-Kalibrierung mit Stabilitätsprüfung

- Die Kalibrierung wartet jetzt selbst auf einen stabilen pH-Messwert. Der Q2 wird alle 5 Sekunden abgefragt; erst wenn der Wert die eingestellte Zeit (Standard 60 s) innerhalb der erlaubten Schwankung (Standard 0,02 pH) bleibt, wird der Kalibrierbefehl gesendet. Wird der Wert in 15 Minuten nicht stabil, startet keine Kalibrierung.
- Live-Anzeige im Panel: Status („Wartet auf stabilen Messwert“ / „Kalibriert – Gerät misst“), aktueller pH, Schwankung, Abstand zum Puffer, Stabilitätsfortschritt und Messkurve. Warten lässt sich abbrechen, solange noch nichts an das Gerät gesendet wurde.
- Neuer Sensor „pH-Kalibrierung“ je Q2 mit demselben Status für Dashboards und Automationen.
- Behoben: Der Haken „Sonde steht in der Pufferlösung“ sprang nach dem Anklicken sofort wieder zurück.

Nach dem Update Home Assistant vollständig neu starten und die Oberfläche neu laden. Geprüft mit simulierten Geräten in Home Assistant und im Browser; eine Prüfung an einem echten Q2 steht noch aus.
