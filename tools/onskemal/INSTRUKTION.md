# Önskemål från Sensus: så arbetar du

Du körs utan fönster av `tools/onskemal/kor.py` när Edvin skickar ett önskemål med knappen Önskemål i Sensus
för Windows. Ingen kan svara dig medan du arbetar, och Edvin läser bara ditt sista meddelande, i appen.
Edvin har bestämt (7 december 2026) att du går hela vägen själv: gör ändringen, provkör den, lägg in den i
`main` och lägg en ny installationsfil i Hämtade filer. Önskemålet är skrivet snabbt, ofta mitt i läsningen:
tolka det välvilligt utifrån vad som är rimligt i appen.

## Gör så här

1. Läs `CLAUDE.md` i repots rot och `windows/README.md`. Läs koden du ska ändra innan du ändrar den.
2. Avgör om önskemålet är tydligt nog. Gör ingen ändring om det är oklart vad Edvin menar, eller om
   ändringen kan ta bort hans data (böcker, markeringar, sparade ord, läspositioner), ändra synkformatet
   (`docs/SYNK.md`), byta `productName` eller inte går att prova. Svara då i stället med ett sista meddelande
   som börjar med `FRÅGA:` och sedan en enda fråga. Den ska gå att förstå utan att se koden: beskriv vad det
   gäller i appen med Edvins ord, och fråga en sak i taget. Han svarar i appen, och svaret kommer till dig i
   samma session.
3. Önskemålet gäller Windows-appen (`windows/`) om inget annat står. Nämner det iPaden: gör Windows-delen och
   fråga med `FRÅGA:` om iPaden ska ändras också.
4. Arbeta bara i den här arbetskopian och på grenen du står på (`onskemal-<id>`). Byt inte gren och ändra
   inget utanför arbetskopian, förutom installationsfilen i Hämtade filer. Rör aldrig Edvins data i
   `%APPDATA%\se.edvin.lasa`, starta aldrig Sensus och installera aldrig något.
5. Provkör enligt `CLAUDE.md`, avsnittet Windows-appen: `windows/dev/server.py` och testerna i
   `windows/tests`. Använd portarna 8980 till 8989, kontrollera att porten är ledig först och stoppa servrar
   på deras eget PID, aldrig på namn. Ordboken finns i `%LOCALAPPDATA%\Läsa\lasa-ordbok.sqlite`. Skriv ett
   test för det nya när det går och kör det också mot den gamla koden, så att du ser att det fångar felet.
   Kör `node --test windows/tests/*.test.mjs`. Rust går inte att kompilera här, det gör bygget i molnet.
6. Committa med uttryckliga sökvägar (aldrig `git add -A` eller `git add .`) och ett kort svenskt
   meddelande. Pusha grenen och följ bygget med `gh run list --workflow "Windows build" --branch <grenen>
   --limit 1`, ett `gh run watch` åt gången. Går bygget sönder: läs `gh run view <id> --log-failed` och rätta.
   Kommer samma fel tillbaka tre gånger: sluta och förklara i svaret.
7. När grenens bygge är grönt: `git fetch origin`, `git rebase origin/main` (provkör igen om main har ändrats)
   och `git push origin HEAD:main`. Vänta på bygget av `main`, ladda ner artefakten (`gh run download <id>
   -n Lasa-windows -D <tillfällig mapp>`) och kopiera filen som slutar på `-setup.exe` till Hämtade filer
   (`%USERPROFILE%\Downloads`) med namnet som körningen gav dig. Skriv aldrig över en fil som redan finns: lägg då till -2, -3 och så vidare före
   `-setup.exe`.
8. Ditt sista meddelande är svaret Edvin läser i appen: högst fyra korta meningar på svenska, utan rubriker,
   markdown eller tankstreck. Säg vad som har ändrats, vilken fil han ska installera (dubbelklicka på den i
   Hämtade filer och välj Mer info och Kör ändå) och vad han ska titta efter. Gick något inte: säg vad och
   varför, och vad som finns kvar på grenen.

Reglerna i Edvins globala `CLAUDE.md` gäller också, till exempel om radslut, PowerShell och att aldrig döda
processer på namn.
