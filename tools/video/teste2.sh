#!/data/data/com.termux/files/usr/bin/bash
# bash teste2.sh    vídeo pelo chip, teste 2, inteiro: põe o firmware no pacote do iOS, confere, prepara a BOOT e, com o seu sim, grava e reinicia.
# Para em qualquer falha, antes de tocar na BOOT. Tudo o que aparece na tela fica em teste2.txt, nesta pasta e em Download.
set -u
cd "$(dirname "$0")" || exit 1
QUER=a089ec96b60cc4072798662d722fe87aa3a6400cb42c90cfc648b438803e2852
BLOCO=54743040
TROCA=/cache/s21xnu/s21-troca.sh
P="${PREFIX:-/data/data/com.termux/files/usr}"

guardar() { su -c "cat '$PWD/teste2.txt' > /sdcard/Download/teste2.txt || cat '$PWD/teste2.txt' > /data/media/0/Download/teste2.txt" 2>/dev/null; }
parar() { echo; echo "PAREI: $*"; echo "A BOOT não foi mudada. Mande este texto, que também está em Download/teste2.txt."; exit 1; }

passos() {
  date
  sha256sum -c SHA256SUMS >/dev/null || parar "algum arquivo do zip está diferente."
  command -v python3 >/dev/null || parar "falta o Python. Rode: pkg install python"
  [ "$(su -c 'id -u')" = 0 ] || parar "o Termux não recebeu acesso root."
  su -c 'ls -l /vendor/firmware/mfc_fw.bin' || parar "o Android não tem /vendor/firmware/mfc_fw.bin."
  echo "== 1. Firmware no pacote do iOS"
  F="LD_LIBRARY_PATH='$P/lib' '$(command -v python3)' '$PWD/ferramentas/video/mfc_drop_add.py'"
  su -c "$F --confirmar GRAVAR-VIDEO" 2>&1 | tee um.txt
  grep -q 'gravado e conferido\|ele já tem este firmware' um.txt || parar "o firmware não foi gravado."
  echo "== 2. Lendo o pacote de novo"
  su -c "$F" 2>&1 | tee um.txt
  grep -q 'ele já tem este firmware' um.txt || parar "o firmware não está no pacote."
  grep -q "s21drop=$BLOCO\$" um.txt || parar "o pacote está em outro lugar, não no bloco $BLOCO."
  echo "== 3. Preparando a BOOT do teste 2"
  gzip -dc video4-boot.img.gz > pronto.img && printf '%s  pronto.img\n' "$QUER" | sha256sum -c - || parar "a imagem não confere."
  su -c "sh $TROCA prepara '$PWD/pronto.img'" || parar "a cópia da imagem para /cache falhou."
  agora="$(su -c 'sha256sum /cache/s21xnu/xnu-boot.img')"
  [ "${agora%% *}" = "$QUER" ] || parar "a cópia em /cache não confere."
  b=/sys/class/power_supply/battery
  t="$(su -c "cat $b/temp")"; c="$(su -c "cat $b/capacity")"
  echo
  echo "PRONTO. Bateria: ${c:-?}%, $(( ${t:-0} / 10 )) °C. Deixe abaixo de 40 °C e tire o cabo antes de continuar."
}

trap 'rm -f um.txt pronto.img' EXIT
passos 2>&1 | tee teste2.txt
r=${PIPESTATUS[0]}
guardar
[ "$r" = 0 ] || exit 1
printf 'Gravar a BOOT e reiniciar no iOS agora? Digite sim: '
read -r sim
if [ "$sim" = sim ]; then
  su -c "sh $TROCA teste"
else
  echo "Nada foi gravado na BOOT. Quando quiser: su -c 'sh $TROCA teste'"
fi
