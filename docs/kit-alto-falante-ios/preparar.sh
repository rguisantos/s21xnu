#!/data/data/com.termux/files/usr/bin/bash
# bash preparar.sh          o som do iOS nos dois alto-falantes; usa o calliope_sram.bin deste aparelho
# bash preparar.sh baixo    o mesmo, no volume do primeiro teste
# bash preparar.sh volta    kit 128, para voltar
# Só copia a imagem para /cache/s21xnu; a BOOT só é gravada depois, por "s21-troca.sh teste".
set -eu
cd "$(dirname "$0")"
sha256sum -c SHA256SUMS
trap 'rm -f base.img kernel.sweet calliope_sram.bin pronto.img' EXIT
rm -f base.img kernel.sweet calliope_sram.bin pronto.img
case "${1:-}" in
  volta) gzip -dc kit128-boot.img.gz > pronto.img ;;
  ""|baixo)
    args="s21snd=5 s21audio=1 s21sndamp=3"
    [ "${1:-}" = baixo ] || args="$args s21sndtop=6 s21sndgain=4"
    command -v python3 >/dev/null && command -v openssl >/dev/null || { echo "Falta: pkg install python openssl" >&2; exit 1; }
    su -c 'cat /vendor/firmware/calliope_sram.bin' > calliope_sram.bin
    [ -s calliope_sram.bin ] || { echo "PAREI: não achei /vendor/firmware/calliope_sram.bin" >&2; exit 1; }
    gzip -dc kit128-boot.img.gz > base.img
    gzip -dc kernel.sweet.gz > kernel.sweet
    python3 swap_kernel.py base.img kernel.sweet pronto.img --args "$args" --calliope calliope_sram.bin ;;
  *) echo "uso: bash preparar.sh [baixo|volta]" >&2; exit 1 ;;
esac
quer="$(sha256sum pronto.img)"
su -c "sh /cache/s21xnu/s21-troca.sh prepara '$PWD/pronto.img'"
agora="$(su -c 'sha256sum /cache/s21xnu/xnu-boot.img')"
[ "${agora%% *}" = "${quer%% *}" ] || { echo "ERRO: a cópia em /cache não confere; não use 'teste'." >&2; exit 1; }
su -c 'sh /cache/s21xnu/s21-troca.sh estado'
echo "Pronto. Para gravar e reiniciar no iOS: su -c 'sh /cache/s21xnu/s21-troca.sh teste'"
