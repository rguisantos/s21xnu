# Modem do S21 Ultra: etapa 1, só leitura

**Rodou no aparelho em 27/12/2026 (log 135) e passou.** O estudo, os endereços e o plano completo estão em `docs/modem-s5123-p3s.md` do repositório
S21-baremetal. Este kernel traz só a etapa 1 (`0280`, `0281`), desligada: sem `s21cp=1` nada é lido.

## O que faz

Trinta segundos depois de o disco responder, uma vez, em segundo plano:

1. lê a revisão do chip (a ordem de energia do plano só vale para EVT1);
2. lê seis registradores de energia do modem no PMU, para saber como o carregador o deixou;
3. lê o índice da partição `radio` e confere o CRC-32 de cada parte do firmware (cerca de 66 MB, em pedaços de 256 KiB);
4. lê as tabelas de clock MIF, CP_CPU e CP que o carregador deixa em `0x90000000`.

## O que não faz

Não liga o modem, não chama o monitor seguro, não grava em registrador nem em partição e não toca na memória do modem. O nome da
partição (`radio`) é fixo no código, e a leitura recusa qualquer bloco fora dela. Não lê a EFS, então não há IMEI nem dado do chip
no log. `tools/test_modem.py` confere isso no texto do código e testa a leitura com um disco inventado.

## Teste

O dono deu o sim para este kit em 27/12/2026, depois que o kit 126 ficou em no máximo 86 °C (log 133). O pacote é o `modem-1.zip`: a BOOT do
kit 126 com este kernel e `s21cp=1`, imagem SHA-256 `33737c7f45695963735cfee1a6b980cfcae592fa219122e4c605b85eedb562b4`, mais o kit 126 para
voltar. Instalar pelo app S21 Kits, depois do teste da câmera. Usar o iOS por dois minutos e coletar o log. Linhas esperadas, todas com `cp: S21CP1`:

| Linha | Bom sinal |
|---|---|
| `chip rev` | `EVT1.x, power-up order known` |
| `modem off` ou `modem powered` | Qualquer um serve; decide a etapa 2 |
| `radio 17920 blocks, TOC count 6` | Igual ao índice já lido do aparelho |
| `part BOOT`, `MAIN`, `VSS`, `INFO` | `ok` em todas |
| `clock MIF`, `CP_CPU`, `CP` | Três listas de frequências |
| `done, nothing was written` | A etapa chegou ao fim |

Sem a última linha, a etapa parou no meio: a linha anterior diz onde. Se o iOS reiniciar, tire `s21cp=1` e envie o log.
