# Entwicklung von Branches und Worktrees

## 1. Wo finde ich einen Branch in der Ordnerstruktur?

### Branches sind **keine eigenen Ordner**

Der Branch `feature/nicegui-migration` existiert **nicht** als separater Ordner auf der Festplatte. Es gibt weiterhin nur **einen** Projektordner:

```
/home/johannes/Nextcloud2/vespa_velutina_python/species_in_media/
```

Was sich ändert, ist nur **welche Version der Dateien** dort gerade liegt.

### So funktioniert das mental

Git ist wie ein **Versionsstapel**, der hinter deinem Ordner liegt:

```
Ordner auf Festplatte:  species_in_media/
                              ↑
                    zeigt gerade auf:
                              ↓
Git-Versionen:    [main]  [feature/nicegui-migration]
                    │              │
                    │              └─ NiceGUI-Experimente
                    └─ stabile Streamlit-Version
```

Du wechselst die Sicht mit:

```bash
git checkout main                      # → Ordner zeigt Streamlit-Version
git checkout feature/nicegui-migration # → Ordner zeigt NiceGUI-Version
```

**Der Ordner-Pfad bleibt gleich, der Inhalt ändert sich.**

### Wie sehe ich, wo ich bin?

```bash
git branch          # listet alle Branches, * markiert den aktuellen
git status          # zeigt oben "On branch ..."
```

### Was passiert mit Streamlit-Dateien beim Wechsel?

`app.py` (Streamlit) ist nicht verschwunden — sie liegt sicher im `main`-Branch. Änderungen in `feature/nicegui-migration` betreffen nur diesen Branch. `main` bleibt unberührt.

### Praxisbeispiel

```bash
# Du bist auf feature/nicegui-migration
ls app.py                              # → die Streamlit-Datei (noch nicht geändert)

# Du änderst app.py für NiceGUI
# ... bearbeitest die Datei ...

git checkout main                      # zurück zur stabilen Version
ls app.py                              # → die ursprüngliche Streamlit-Datei (unverändert!)

git checkout feature/nicegui-migration # zurück zum Experiment
ls app.py                              # → wieder die NiceGUI-Version
```

---

## 2. Worktrees als Alternative

Git Worktrees legen jeden Branch wirklich als **separaten Ordner** an:

```
species_in_media/                    ← main (Streamlit)
species_in_media-nicegui/            ← feature/nicegui-migration
```

So sind beide Versionen gleichzeitig im Dateimanager sichtbar und können nebeneinander verglichen werden.

### Nachteile von Worktrees

**1. Speicherplatz**
Alle Dateien existieren doppelt:

- `data/articles/` (Parquet-Cache) — wächst mit der Nutzung
- `data/geocache.json` — wird in beiden Ordnern unabhängig befüllt
- `data/boundaries/natural_earth/` (Shapefile, ~150 MB)

→ Bei diesem Projekt etwa 200–300 MB extra.

**2. `.env` muss kopiert werden**
`.env` ist in `.gitignore` → existiert nur im aktuellen Worktree. Sie muss manuell in den zweiten Ordner kopiert werden, sonst fehlen Bluesky/Guardian-Keys.

**3. Verwechslungsgefahr**
Zwei sehr ähnliche Ordner im Dateimanager. Beim Bearbeiten muss man sich bewusst sein, in welchem Worktree man gerade ist. Editor- und Terminal-Tabs können das verschleiern.

**4. Caches und Build-Artefakte**
`__pycache__/`, `.streamlit/`, ggf. `node_modules` — alles existiert separat. Bei Python meist harmlos, kann aber Verwirrung stiften.

**5. Port-Konflikte**
Bei parallelem Betrieb (Streamlit auf 8502, NiceGUI auf 8080) müssen die Ports manuell auseinandergehalten werden.

**6. Git-Operationen nur im jeweiligen Worktree**
Commits, Pulls etc. wirken nur auf den Branch des aktuellen Worktrees. Normalerweise gewollt, kann aber irritieren.

### Wann sind Worktrees gut?

- Beide Apps **gleichzeitig im Browser** vergleichen (Streamlit vs. NiceGUI Side-by-Side)
- Häufiges Springen zwischen den Versionen
- Code aus der alten Version direkt kopieren, ohne Branch zu wechseln

### Wann reicht normales Branch-Switching?

- Fokussierte Arbeit an einer Version
- Nur gelegentlicher Blick auf die andere
- Speicherplatz sparen

### Empfehlung für dieses Projekt

**Normales Branch-Switching genügt** während der NiceGUI-Migration:

1. Die Migration ist ein längerer Prozess — Fokus auf NiceGUI über mehrere Sitzungen
2. Falls die alte Streamlit-Version angeschaut werden soll, reicht `git checkout main`
3. Die deployed HuggingFace-Version läuft live weiter und ist online vergleichbar
4. Ein Worktree kann jederzeit nachträglich angelegt werden

### Worktree-Befehle (falls später gewünscht)

```bash
# Worktree für NiceGUI-Branch anlegen
git worktree add ../species_in_media-nicegui feature/nicegui-migration

# Liste aller Worktrees
git worktree list

# Worktree wieder entfernen
git worktree remove ../species_in_media-nicegui
```
