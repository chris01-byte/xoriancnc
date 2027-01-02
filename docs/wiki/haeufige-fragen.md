# Häufige Fragen

*[Zur Startseite des Wikis](README.md)*

## Allgemein

### Was ist der Unterschied zwischen XorianCNC und LinuxCNC?

LinuxCNC rechnet die Bewegung und regelt die Achsen. XorianCNC ist alles darüber: Oberfläche, Einrichtung,
Prüfungen und Überwachung. LinuxCNC selbst bleibt unverändert.

### Kann ich damit schon fräsen?

Nein. Bisher ist alles nur im Simulator geprüft. Was fehlt, steht unter
[Inbetriebnahme](inbetriebnahme.md#der-weg-zur-echten-maschine).

### Welche Maschinen gehen?

Vorgesehen sind Fräsen mit drei Achsen und einer Mesa-Karte 7i76E, 7i95 oder 7i96S, siehe
[Maschinenprofil](maschinenprofil.md#welche-karten-gehen). Drehmaschinen, vierte Achsen, zwei Motoren an einer Achse
und andere Karten gibt es nicht.

### Muss ich für meine Maschine etwas programmieren?

Nein. Am Bildschirm trägt man ein, was in Schaltplan und Datenblättern steht, und danach führt eine Inbetriebnahme Schritt
für Schritt an die Maschine. Wie das geht, steht unter [Eine Maschine einrichten](neue-maschine.md).

### Was kostet es?

Nichts. XorianCNC ist freie Software unter der GNU GPL ab Version 2, siehe [Lizenzen](../lizenzen.md).

### Läuft es unter Windows oder auf dem Mac?

Der Rechner an der Maschine braucht Ubuntu 26.04. Zum Ausprobieren genügt eine virtuelle Maschine damit.

## Bedienung

### Warum muss ich nach jedem Ausschalten neu referenzieren?

Ohne Strom lassen sich Achsen von Hand verschieben, und die Steuerung merkt es nicht. Danach würde sie an die
falsche Stelle fahren.

### Warum lässt sich meine neue Maschine nicht einschalten?

Solange auf der Taste **„Inbetriebnahme fehlt“** steht, hat noch niemand nachgewiesen, dass Not-Aus und Schalter wirken.
Unter **„Konfiguration“** führt **„Inbetriebnahme“** durch die ersten drei Seiten, siehe
[Was ohne Nachweis nicht geht](neue-maschine.md#was-ohne-nachweis-nicht-geht). Im Simulator gibt es das nicht.

### Muss ich die Inbetriebnahme nach jeder Änderung am Profil wiederholen?

Nein, nur was an der Änderung hängt. Wer eine Klemme ändert, prüft diese Klemme neu, siehe
[Später etwas ändern](neue-maschine.md#später-etwas-ändern).

### Z sinkt nach dem Ausschalten ab. Was kann ich tun?

Sicher hilft nur die Mechanik: eine Bremse oder ein Gewichtsausgleich. Die Software kann vor dem Ausschalten an eine Stelle
fahren, wo es nichts ausmacht. Dafür gibt es [**„Parken und ausschalten“**](bedienung.md#parken-und-ausschalten).

### Warum ist „Start“ grau?

Die Maschine muss eingeschaltet, referenziert und **„Bereit“** sein, und ein Programm muss geladen sein.
Hochladen allein genügt nicht.

### Warum muss ich manche Knöpfe eine Sekunde halten?

Danach laufen Spindel und Achsen sofort an, während vielleicht noch eine Hand in der Maschine ist. Ein
versehentliches Antippen soll das nicht auslösen.

### Was passiert, wenn der Browser abstürzt?

Ein Programm läuft weiter, ein gehaltener Jog hält an. Soll die Maschine sofort stehen: Not-Aus. Am Rechner der
Maschine kommt das Fenster von allein wieder, sonst [öffnet man ein neues](stoerungen.md#das-fenster-ist-zu). Es zeigt, was
die Maschine gerade tut.

### Kann ich mitten im Programm wieder einsteigen?

Nein. Ein neuer Start beginnt immer mit der ersten Zeile.

### Kann ich ein Programm ausprobieren, ohne zu fräsen?

Ja, als [Probelauf](programme.md#probelauf): Z bleibt ganz oben gesperrt, X und Y fahren das Programm ab. Wie tief es
geht, zeigt nur die Bahnvorschau.

### Das Werkzeug steht noch über dem letzten Teil. Muss ich es erst wegfahren?

Nein. Im Startdialog [**„Sicher anfahren“**](programme.md#sicher-anfahren) wählen. Dann fährt zuerst Z ganz nach oben,
danach fahren X und Y über den ersten Schnitt, und erst dort beginnt das Programm.

### Kann die Maschine selbst antasten und Werkzeuge messen?

Ja, mit einem Taster in der Spindel und einem Messtaster auf dem Tisch. Man kann auch nur eines davon haben. Beides steht
unter [Antasten](antasten.md), und im Simulator lässt es sich ohne Gerät ausprobieren.

### Kann ich die Maschine vom Handy aus bedienen?

Nein, nur zusehen. Wer eine Maschine bewegt, muss danebenstehen.

## Zugang

### Die Seite sagt „Kein Zugang“. Was nun?

Die Adresse braucht den Zugangsschlüssel hinter dem `#`. Wie man sie bekommt, steht unter
[Das Fenster ist zu](stoerungen.md#das-fenster-ist-zu).

### Warum überhaupt ein Schlüssel?

Ohne ihn konnte jede Webseite, die im selben Browser offen war, die Maschine fahren. Das hat die Prüfung im
Dezember 2026 gezeigt.

### Ich habe das Kennwort zum Zusehen vergessen.

Die Maschine ausschalten, am Textbildschirm `sudo xoriancnc lan-access` eingeben und ein neues vergeben, siehe
[Zusehen im Netz](../service/installation.md#zusehen-im-netz). Die Geräte fragen dann von selbst nach dem neuen.

## Update und Sicherung

### Kann ein Update die Maschine lahmlegen?

Dagegen ist vorgesorgt. Die neue Version hat eine Minute Zeit, sich zu bewähren. Gelingt ihr das nicht oder fällt der Strom aus,
läuft danach wieder die alte mit allen Daten. Auch später geht es mit einem Befehl zurück. Siehe
[Aktualisieren](installation.md#aktualisieren).

### Was ist, wenn der Rechner kaputtgeht?

Auf einem neuen Rechner XorianCNC installieren und die letzte [Sicherung](installation.md#sichern) zurückspielen. Ohne eine ist
alles neu einzurichten, deshalb gehört nach der Inbetriebnahme eine auf einen Stick.

### Warum fragt nach dem Zurückspielen der Startdialog nach jedem Nullpunkt?

Weil die Sicherung nicht weiß, was inzwischen auf dem Tisch liegt. Sonst führe das erste Programm an einer Stelle, an der vor
Wochen ein anderes Teil lag.

## Programme

### Mein Programm lässt sich nicht hochladen.

Der Bildschirm nennt den Grund. Meist ist es eine gesperrte Zeile, dann steht ihre Nummer dabei, oder die Größe (höchstens
1 MiB). Geht der Name nicht, schlägt er einen anderen vor. Die [Regeln](programme.md#regeln-für-die-datei) nennen alles.

### Der Startdialog fragt nach einem Teil, das längst weg ist.

Die Steuerung kann nicht nachsehen. Unter der Frage stehen die Bereiche, in denen sie noch eines vermutet. Steht dort keines
mehr, **„Hier steht keines mehr“** eine Sekunde halten, und sie fragt nicht wieder danach
([mehr dazu](nullpunkte-und-werkzeuge.md#mehrere-teile)).

### Zwei Leute ändern dasselbe Programm. Wer gewinnt?

Wer zuerst speichert. Beim zweiten steht dann da, dass dort inzwischen etwas anderes steht, und er entscheidet: trotzdem
überschreiben, oder unter einem anderen Namen speichern. Verloren geht nichts, ohne dass es jemand bestätigt.

### Der Start ist gesperrt, aber das Programm ist richtig.

Der Dialog nennt Zeile und Grund. Manche Befehle führt LinuxCNC nachweislich anders aus, als sie dastehen,
etwa bestimmte volle Kreise. Was stattdessen geht, steht unter [Programme](programme.md#was-gesperrt-ist).

### Kommt G-Code aus Fusion durch?

Vermutlich, mit dem Postprozessor für LinuxCNC und den
[genannten Einstellungen](programme.md#programme-aus-cam). Ausprobiert ist es noch nicht.

## KI-Agenten

### Kann mir ein KI-Agent beim Bedienen helfen?

Erklären ja: Dieses Wiki ist dafür gemacht. Die Maschine bewegen darf er nicht. Geplant ist, dass Agenten
Aufträge vorbereiten und ein Mensch startet, siehe
[Für KI-Agenten](fuer-ki-agenten.md#geplant-agenten-bereiten-aufträge-vor).
