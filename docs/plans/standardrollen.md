# Standardrollen der Kreisorganisation

Dieses Dokument beschreibt, wie die vier Standardrollen (Circle Lead, Circle Representative, Facilitator, Secretary) in das bestehende Organisationsmodul integriert werden. Es gibt keine parallele Datenstruktur: Standardrollen sind normale Zeilen der Tabelle `roles` mit einem stabilen `role_type`, Besetzungen sind normale Zeilen von `role_assignments`.

## Analyse des Bestands

- Kreise (`circles`), Rollen (`roles`), Besetzungen (`role_assignments`) und Meetings (`meetings`, `meeting_participants`) existieren bereits. Governance-Änderungen laufen über `services/governance.py` (`apply_op`) und werden in `governance_changes` versioniert.
- Governance-Berechtigung bedeutet bisher: Inhaber einer Rolle mit `can_govern` im Kreis oder einem übergeordneten Kreis, oder Organisations-Administrator (`services/ctx.py`).
- Die Demo-Daten enthalten bereits Rollen namens „Facilitator“, „Secretary“ und „… Lead“. Sie werden beim Start zugeordnet, nicht doppelt angelegt.
- Besetzungen kennen bisher nur `deleted_at` (aktiv/entfernt). Eine Historie mit Beginn, Ende und Wahlbezug fehlt.

## Look & feel

Die neuen Oberflächen bleiben im bestehenden Designsystem (`kit.tsx`: `Section`, `Pill`, `Avatar`, `paper-card`). Es entsteht kein neues Layout.

- Standardrollen erscheinen als eigener Reiter „Standardrollen“ der Kreisansicht, mit vier Karten.
- Rollenarten sind visuell getrennt: Standardrolle (dunkle Pill „Standardrolle“), fachliche Rolle (neutral), projektbezogene Rolle (Pill „Projekt“).
- Unbesetzte Standardrollen tragen eine auffällige ocker/rote Kennzeichnung „Unbesetzt“.
- Der Wahlprozess ist eine eigene Seite mit Schrittleiste (Nominierung, Vorschlag, Einwände, Bestätigung).

## Datenmodell (Migration V009, nur additiv)

- `roles.role_type` (`CIRCLE_LEAD`, `CIRCLE_REPRESENTATIVE`, `FACILITATOR`, `SECRETARY`, `CUSTOM`), `needs_review`, `review_note`, `template_customized`, `project_id`. Ein Teil-Unique-Index verhindert zwei gleiche Standardrollentypen pro Kreis.
- `role_assignments`: `assignment_type` (`direct`, `appointment`, `election`), `valid_from`, `valid_to`, `ended_reason`, `election_id`, `decision_note`, `decided_by`. Beendete Besetzungen bleiben als Historie erhalten (`deleted_at` gesetzt).
- `role_elections`, `election_nominations`, `election_objections`: der moderierte Wahlprozess.
- `standard_role_templates` und `standard_role_template_history`: organisationsweite Konfiguration mit Versionierung.
- `meetings.secretary_id` und `meeting_calendar_outbox` (Ereignisse für die Outlook-Synchronisation).

## Regeln

- Standardrollen lassen sich nicht löschen, nicht in einen anderen Kreis verschieben und nicht auf mehrere Inhaber erweitern. Sie dürfen unbesetzt sein.
- Ein Kreis ohne übergeordneten Kreis hat keinen Circle Representative; beim Verschieben wird die Rolle ergänzt oder (wenn unbesetzt) entfernt.
- Besetzung Circle Lead: Inhaber des Circle Lead des übergeordneten Kreises, bei obersten Kreisen ein Administrator. Die Entscheidung wird dokumentiert (`governance_decisions`, Notiz an der Besetzung).
- Besetzung der übrigen Standardrollen: Wahl durch die stimmberechtigten Mitglieder, sofern die Konfiguration nichts anderes sagt.
- Wahl moderieren: Facilitator des Kreises (bei der Wahl des Facilitators selbst der Circle Lead), Administratoren. Wahlergebnis dokumentieren: Moderation oder Secretary.
- Eine abgeleitete Mitgliedschaft (Circle Representative eines Unterkreises ist Mitglied im übergeordneten Kreis) wird aus der Besetzung berechnet, nie gespeichert, und erzeugt weder Rollen noch Systemrechte.

## Aufbau der Umsetzung

- `services/standard_roles.py`: Vorlagen, Anlage fehlender Rollen, Zuordnung von Altbestand, Mitgliedschaft, Berechtigungen.
- `routes/standard_roles.py`: Kreisübersicht, Besetzung, Wahlprozess, Konfiguration.
- Anpassungen in `governance.py` (Kreis anlegen/verschieben/löschen, Rollenschutz), `meetings.py`, `people.py`, `orgdata.py`, Seed und Bootstrap.
- Frontend: `StandardRoles.tsx`, `ElectionDetail.tsx`, Anpassungen in Kreis-, Personen-, Meine-Rollen-, Meeting- und Admin-Seiten, deutsche Texte.

## Migration bestehender Kreise

Beim Start (nach den Migrationen) läuft ein idempotenter Abgleich: eindeutige Altrollen werden dem Typ zugeordnet (Texte und Inhaber bleiben unverändert), fehlende Rollen ergänzt, mehrdeutige Fälle mit `needs_review` gekennzeichnet und nicht angefasst. Administratoren lösen sie über die Kreisansicht auf. Es wird nichts gelöscht.
