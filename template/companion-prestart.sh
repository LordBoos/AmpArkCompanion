#!/bin/sh
# Krok před startem: sloučí overrides a nastavení módů z listfile do ini serveru.
# Použití: companion-prestart.sh <instance_dir> <base_dir>. Chyba = exit != 0 (AMP server nespustí).
# POSIX sh + awk (mawk stačí).
set -u
inst=${1:?instance_dir}; base=${2:?base_dir}
cl="$inst/companion"
cfg="$base/ShooterGame/Saved/Config/WindowsServer"
new=""; out=""; names=""
trap 'rm -f "$new" "$out" "$names"' EXIT
trap 'exit 1' INT TERM
die() { echo "companion-prestart: $*" >&2; exit 1; }

# Vypíše listfile na stdout; chybějící = prázdný, nečitelný = chyba.
readlist() {
    [ -e "$cl/$1" ] || return 0
    [ -r "$cl/$1" ] || die "nelze číst $cl/$1"
    cat "$cl/$1" || die "nelze číst $cl/$1"
}

# Vstupy awk: m=1 listfile, m=2 seznam dříve vložených sekcí, m=3 cílový ini.
OVERRIDES='
function trim(s) { gsub(/\r/, "", s); gsub(/^[ \t]+|[ \t]+$/, "", s); return s }
function ours(s) { return tolower(s) ~ /^(configoverrideitemmaxquantity|configoverrideitemcraftingcosts|npcreplacements)[ \t]*=/ }
function flush(   i) { if (!done) for (i = 1; i <= n; i++) print add[i]; done = 1 }
m == 1 { l = trim($0); if (ours(l)) add[++n] = l; next }   # jiné řádky (překlepy, hlavičky) se ignorují
m == 2 { next }
{
    line = $0; gsub(/\r/, "", line); t = trim(line)
    if (t ~ /^\[.*\]$/) {
        if (insec) flush()
        insec = (tolower(t) == "[/script/shootergame.shootergamemode]")
        if (insec) found = 1
    } else if (insec && ours(t)) next
    print line
}
END {
    if (insec) flush()
    if (!found) { print "[/Script/ShooterGame.ShooterGameMode]"; done = 0; flush() }
}'

MODS='
function trim(s) { gsub(/\r/, "", s); gsub(/^[ \t]+|[ \t]+$/, "", s); return s }
function hdr(t) { return t ~ /^\[.*\]$/ }
BEGIN {
    split("/script/shootergame.shootergamemode serversettings sessionsettings /script/engine.gamesession messageoftheday /script/shootergame.shootergameusersettings", a, " ")
    for (i in a) amp[a[i]] = 1   # sekce spravované AMP: z listfile se nikdy neberou
}
m == 1 {
    t = trim($0); if (t == "") next
    if (hdr(t)) { name = substr(t, 2, length(t) - 2); k = tolower(name)
        if ((k in body) || (k in amp)) { cur = ""; next }   # duplicitní sekce: platí první
        body[k] = ""; order[++n] = k; nm[k] = name; cur = k }
    else if (cur != "") body[cur] = body[cur] t "\n"
    next
}
m == 2 { t = trim($0); if (t != "") old[tolower(t)] = 1; next }
{
    t = trim($0); if (t == "") next
    if (hdr(t)) {
        k = tolower(substr(t, 2, length(t) - 2))
        if (k in body) {
            skip = 1
            if (!(k in done)) { done[k] = 1; print "[" nm[k] "]"; printf "%s", body[k] }
        } else if ((k in old) && !(k in amp)) skip = 1   # dříve vložená sekce, už není v listfile
        else { skip = 0; print t }
    } else if (!skip) print t
}
END {
    for (i = 1; i <= n; i++) {
        if (!(order[i] in done)) { print "[" nm[order[i]] "]"; printf "%s", body[order[i]] }
        print nm[order[i]] > names
    }
}'

# merge <awk-program> <listfile> <target> [statefile]: zápis přes dočasný soubor + mv, práva cíle zůstanou
merge() {
    target=$3; state=${4:-}
    mkdir -p "$(dirname "$target")" || die "nelze vytvořit adresář pro $target"
    out=$(mktemp "$target.XXXXXX") || die "nelze vytvořit dočasný soubor pro $target"
    if [ -f "$target" ]; then
        src=$target
        cp -p "$target" "$out" || die "nelze zkopírovat $target"
    else
        src=/dev/null
        chmod 644 "$out" || die "nelze nastavit práva $out"
    fi
    nf=/dev/null; old=/dev/null
    if [ -n "$state" ]; then
        names=$(mktemp "$state.XXXXXX") || die "nelze vytvořit dočasný soubor pro $state"
        nf=$names; [ -f "$state" ] && old=$state
    fi
    awk -v names="$nf" "$1" m=1 "$2" m=2 "$old" m=3 "$src" > "$out" || die "awk selhal pro $target"
    mv "$out" "$target" || die "nelze zapsat $target"
    out=""
    if [ -n "$state" ]; then mv "$names" "$state" || die "nelze zapsat $state"; fi
    names=""
}

new=$(mktemp) || die "mktemp"
{ readlist stacks.txt; readlist crafting.txt; readlist npc.txt; } > "$new" || exit 1
merge "$OVERRIDES" "$new" "$cfg/Game.ini"

for pair in "gus:GameUserSettings.ini" "game:Game.ini"; do
    f=${pair%%:*}; t=${pair#*:}
    readlist "modsettings-$f.txt" > "$new" || exit 1
    # i prázdný listfile se zpracuje, pokud je co uklidit po minulém běhu
    if [ -s "$new" ] || [ -s "$cl/.merged-$f" ]; then merge "$MODS" "$new" "$cfg/$t" "$cl/.merged-$f"; fi
done
exit 0
