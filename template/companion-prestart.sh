#!/bin/sh
# Krok před startem: sloučí overrides a nastavení módů z listfile do ini serveru.
# Použití: companion-prestart.sh <instance_dir> <base_dir>. Chyba = exit != 0 (AMP server nespustí).
# POSIX sh + awk (mawk stačí).
set -u
inst=${1:?instance_dir}; base=${2:?base_dir}
cl="$inst/companion"
cfg="$base/ShooterGame/Saved/Config/WindowsServer"
tmps=""
trap 'rm -f $tmps' EXIT INT TERM
die() { echo "companion-prestart: $*" >&2; exit 1; }

# Vypíše listfile na stdout; chybějící = prázdný, nečitelný = chyba.
readlist() {
    [ -e "$cl/$1" ] || return 0
    [ -r "$cl/$1" ] || die "nelze číst $cl/$1"
    cat "$cl/$1" || die "nelze číst $cl/$1"
}

OVERRIDES='
function trim(s) { gsub(/\r/, "", s); gsub(/^[ \t]+|[ \t]+$/, "", s); return s }
function flush(   i) { if (!done) for (i = 1; i <= n; i++) print add[i]; done = 1 }
FILENAME == ARGV[1] { l = trim($0); if (l != "") add[++n] = l; next }
{
    line = $0; gsub(/\r/, "", line); t = trim(line)
    if (t ~ /^\[.*\]$/) {
        if (insec) flush()
        insec = (tolower(t) == "[/script/shootergame.shootergamemode]")
        if (insec) found = 1
    } else if (insec && tolower(t) ~ /^(configoverrideitemmaxquantity|configoverrideitemcraftingcosts|npcreplacements)[ \t]*=/) next
    print line
}
END {
    if (insec) flush()
    if (!found) { print "[/Script/ShooterGame.ShooterGameMode]"; done = 0; flush() }
}'

MODS='
function trim(s) { gsub(/\r/, "", s); gsub(/^[ \t]+|[ \t]+$/, "", s); return s }
function hdr(t) { return t ~ /^\[.*\]$/ }
FILENAME == ARGV[1] {
    t = trim($0); if (t == "") next
    if (hdr(t)) { name = substr(t, 2, length(t) - 2); k = tolower(name)
        if (k in body) { cur = ""; next }   # duplicitní sekce v listfile: platí první
        body[k] = ""; cnt[k] = 0; order[++n] = k; nm[k] = name; cur = k }
    else if (cur != "") { cnt[cur]++; body[cur] = body[cur] t "\n" }
    next
}
{
    t = trim($0); if (t == "") next
    if (hdr(t)) {
        k = tolower(substr(t, 2, length(t) - 2))
        if (k in body) {
            skip = 1
            if (!(k in done)) { done[k] = 1; print "[" nm[k] "]"; printf "%s", body[k] }
        } else { skip = 0; print t }
    } else if (!skip) print t
}
END { for (i = 1; i <= n; i++) if (!(order[i] in done)) { print "[" nm[order[i]] "]"; printf "%s", body[order[i]] } }'

# merge <awk-program> <listfile> <target>: zápis přes dočasný soubor + mv
merge() {
    target=$3
    mkdir -p "$(dirname "$target")" || die "nelze vytvořit adresář pro $target"
    out=$(mktemp "$target.XXXXXX") || die "nelze vytvořit dočasný soubor pro $target"
    tmps="$tmps $out"
    src=/dev/null; [ -f "$target" ] && src=$target
    awk "$1" "$2" "$src" > "$out" || die "awk selhal pro $target"
    mv "$out" "$target" || die "nelze zapsat $target"
}

new=$(mktemp) || die "mktemp"; tmps="$tmps $new"
{ readlist stacks.txt; readlist crafting.txt; readlist npc.txt; } > "$new" || exit 1
merge "$OVERRIDES" "$new" "$cfg/Game.ini"

for pair in "modsettings-gus.txt:GameUserSettings.ini" "modsettings-game.txt:Game.ini"; do
    f=${pair%%:*}; t=${pair#*:}
    readlist "$f" > "$new" || exit 1
    [ -s "$new" ] && merge "$MODS" "$new" "$cfg/$t"
done
exit 0
