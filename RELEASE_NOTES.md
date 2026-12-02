# CaperPlus 0.4.1: Kalibrierbefehl korrigiert

- Behoben: Die Cloud lehnte den Kalibrierbefehl mit HTTP 400 ab. Er wird jetzt im Gizwits-Format (`attrs`) gesendet.
- Fehlermeldungen der Cloud enthalten jetzt den Gizwits-Fehlercode und -text.
- Die Stabilitätsprüfung wartet auf mindestens eine neue Meldung des Q2 seit dem Start. Das Panel zeigt, wie viele neue Meldungen kamen und wann die letzte war.

Nach dem Update Home Assistant vollständig neu starten und die Oberfläche neu laden. Geprüft mit simulierter Cloud und simuliertem Q2; der korrigierte Befehl ist noch nicht an einem echten Q2 bestätigt.
