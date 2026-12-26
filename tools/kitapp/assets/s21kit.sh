#!/system/bin/sh
# s21kit.sh — a parte com root do app S21 Kits. Quem grava é sempre o s21-troca.sh que já está em /cache/s21xnu.
#
#   estado                     linhas chave=valor, e log=N TAMANHO DATA para cada log guardado
#   prepara IMG SHA BASES      BASES: hashes aceitos em xnu-boot.img, separados por vírgula, ou "-"
#   grava SHA AUTO             grava a imagem preparada (tem de ser a do SHA) e reinicia. AUTO=1 deixa um
#                              openrecoveryscript: a Fox guarda o log e volta ao Android sozinha
#   log N                      escreve o log N na saída
#
# Variáveis (testes): as do s21-troca.sh, e S21XNU_ORS.
set -u
export PATH="$PATH:/system/bin:/system/xbin"
DIR=${S21XNU_DIR:-/cache/s21xnu}
ORS=${S21XNU_ORS:-/cache/recovery/openrecoveryscript}
TROCA=$DIR/s21-troca.sh
VOLTA="cmd sh $DIR/s21-log.sh volta"

die() { echo "ERRO: $*"; exit 1; }
sha() { sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }
nosso_ors() { [ -f "$ORS" ] && [ "$(cat "$ORS")" = "$VOLTA" ]; }
need() { [ -f "$TROCA" ] || die "não achei $TROCA; este aparelho ainda não tem o s21-troca.sh preparado"; }

case "${1:-}" in
estado)
	[ -f "$TROCA" ] && echo "troca=1"
	[ -f "$DIR/s21-log.sh" ] && echo "coletor=1"
	echo "preparado=$(sha "$DIR/xnu-boot.img")"
	# com o Android de volta na BOOT, o pedido à Fox não serve mais; com o iOS gravado, ele ainda vai ser usado
	if nosso_ors && sh "$DIR/s21xnu-switch.sh" status 2>/dev/null | grep -q ': stock$'; then rm -f "$ORS"; fi
	for f in "$DIR"/xnu-log-*.txt; do
		[ -f "$f" ] || continue
		n=${f##*/xnu-log-}; n=${n%.txt}
		case "$n" in ''|*[!0-9]*) continue ;; esac
		echo "log=$n $(stat -c '%s %Y' "$f")"
	done
	;;
prepara)
	[ $# -eq 4 ] || die "uso: prepara IMG SHA BASES"
	need
	[ "$(sha "$2")" = "$3" ] || die "a imagem não confere com o hash do kit"
	if [ "$4" != - ]; then
		tem=$(sha "$DIR/xnu-boot.img")
		case ",$4,$3," in
			*",$tem,"*) [ -n "$tem" ] || die "não há kit preparado em $DIR" ;;
			*) die "o kit preparado no aparelho (${tem:-nenhum}) não é um dos que este kit aceita; nada foi trocado" ;;
		esac
	fi
	sh "$TROCA" prepara "$2" 2>&1 || die "o s21-troca.sh recusou; a BOOT não mudou"
	[ "$(sha "$DIR/xnu-boot.img")" = "$3" ] || die "a cópia em $DIR não confere"
	echo "OK"
	;;
grava)
	[ $# -eq 3 ] || die "uso: grava SHA AUTO"
	need
	[ "$(sha "$DIR/xnu-boot.img")" = "$2" ] || die "a imagem preparada não é a deste kit; nada foi gravado"
	if [ "$3" = 1 ]; then
		if [ ! -f "$DIR/s21-log.sh" ]; then
			echo "AVISO: falta $DIR/s21-log.sh; a volta pela Fox será manual"
		elif [ -e "$ORS" ] && ! nosso_ors; then
			echo "AVISO: já existe outro $ORS; a volta pela Fox será manual"
		else
			mkdir -p "${ORS%/*}" && echo "$VOLTA" > "$ORS" || echo "AVISO: não consegui escrever $ORS; a volta será manual"
			sync
		fi
	elif nosso_ors; then
		rm -f "$ORS"
	fi
	sh "$TROCA" teste 2>&1 || { nosso_ors && rm -f "$ORS"; die "a gravação falhou; não reinicie antes de ver o estado"; }
	echo "OK"
	;;
log)
	case "${2:-}" in ''|*[!0-9]*) die "uso: log N" ;; esac
	exec cat "$DIR/xnu-log-$2.txt"
	;;
*) die "comando desconhecido: ${1:-}" ;;
esac
