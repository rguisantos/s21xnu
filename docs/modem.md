# Modem do S21 Ultra: etapas 1 e 2

A etapa 1 (só leitura) vem primeiro; a etapa 2 (liga e desliga a energia) está no fim.

## Etapa 1: só leitura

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

## Etapa 2: liga a energia por um instante e desliga

**Ainda não rodou no aparelho.** O dono deu o sim para preparar em 27/12/2026, instalando só depois do backup de `efs`, `sec_efs`, `cpefs` e
`radio`. O backup foi feito e copiado para fora do aparelho no mesmo dia. Patches `0282` e `0283`, desligados: só com `s21cp=2`, uma vez por início.

A ordem é a da Samsung para EVT1. Trinta segundos depois de o disco responder:

1. Confere as travas. O chip tem que ser EVT1, o modem tem que estar desligado e o firmware de energia (APM) tem que responder a uma leitura
   do PMIC. Se uma falhar, nada é gravado.
2. `CP_OUT` bit 16 = 0; `CP_CTRL_S` bit 3 = 1, pelo monitor seguro, com releitura.
3. `SYSTEM_OUT` bit 9 = 1; espera `VGPIO_TX_MONITOR` bit 29; 280 µs; `CP_OUT` bit 22 = 1.
4. `CP_CONFIGURATION` bit 0 = 1; espera `CP_STATUS` bit 0 e `CP_IN` bit 4.
5. Lê o estado, espera 50 ms, lê de novo e desliga: `CP_CONFIGURATION` bit 0 = 0, espera `CP_STATUS` bit 0 = 0.
6. Confere outra vez se o APM responde.

Cada espera termina em 200 ms. Um erro antes do passo 4 impede o passo 4; um erro nele retira o pedido de energia. Cada gravação aparece no log
antes de acontecer, então um travamento deixa o nome do passo na última linha `cp:`.

Grava só nesses quatro registradores e em `CP_CTRL_S`. Não grava em partição, não carrega firmware (o modem não executa nada e não há rádio) e
não toca na memória do modem nem em `AP2CP_CFG`. Como na Samsung, `SYSTEM_OUT` bit 9, `CP_OUT` bit 22 e `CP_CTRL_S` bit 3 ficam ligados até o
próximo reinício.

**Risco.** Se a sequência estiver errada para este aparelho, o APM para de responder até reiniciar: o botão de ligar e o desligamento pelo iOS
deixam de funcionar, e o aparelho pode travar ou reiniciar. A saída é segurar Volume para baixo e o botão de ligar. O teste se repete a cada
início do iOS enquanto este kit estiver instalado.

| Linha `cp: S21CP2` | Bom sinal |
|---|---|
| `before: power firmware answers` | As travas passaram |
| `wait VGPIO`, `CP_STATUS`, `CP_IN` | `ok` nas três |
| `on: conf 00000001 status 00000001` | O modem ligou |
| `on: power firmware answers` | O APM aguentou |
| `done: power on ok, power off ok, power firmware ok` | A etapa passou |

`tools/test_modem_power.py` roda o código do kernel contra um PMU, um monitor e um APM inventados: faz cada passo falhar e confere a ordem
exata das gravações, as recusas, os limites de tempo e a volta.

### O pacote `modem-2.zip`

Kernel do run [52219616469](https://github.com/rguisantos/s21xnu/actions/runs/52219616469) (commit `33c1cd4`), que compilou e passou nos testes
em 28/12/2026. `tools/pack_modem2.py` monta o pacote a partir do `kit127.zip` publicado e do kernel: a BOOT do kit 126 com esse kernel e
`s21cp=2`, e o kit 127, sem mudança, para voltar. A base é o kit 126, como no `modem-1.zip`, que já rodou no aparelho; por isso o botão do
Bluetooth do kit 127 não funciona durante o teste.

    python3 tools/pack_modem2.py kit127.zip modem2-kernel.zip modem-2.zip

O `modem2-kernel.zip` (6,7 MB) sai do run [52224694119](https://github.com/rguisantos/s21xnu/actions/runs/52224694119): é só o kernel do run
acima, SHA-256 `e06b53659f7a069287fe9a5ccf69fa8d03b7a70356673861a859c879cdcf44d1`, já posto e relido em uma imagem inventada de 64 MiB.
O programa recusa qualquer outro kernel, um kit 127 diferente do publicado e qualquer mudança além do kernel e do argumento, e relê o pacote
como o app faz. `tools/test_pack_modem2.py kit127.zip` testa isso com um kernel inventado.

**Montado em 28/12/2026, ainda não rodou no aparelho.** `modem-2.zip` tem SHA-256
`08b2db36aec84ea7cca95ed952087160dee150e02bcfa5a585f8399372d801d2`, e a imagem do teste, `3a61d6728264e17465cf9d97ec9a44ec9b4b5bd8bc8167b17d7d34a8bf191931`.
Relida e comparada com a do kit 126: mudam só o kernel e `s21cp=2`. A imagem do kit 127 é byte a byte a publicada.

A ordem de energia foi conferida outra vez, linha por linha, com `cal-if/exynos2100/pmucal_cp_exynos2100.h` e `cal-if/pmucal_cp.c` da Samsung
(`xfwdrev/android_kernel_samsung_ex2100`, commit `dd57fa9`): registradores, bits, espera de 280 µs, limite de 200 ms e as chamadas ao monitor
seguro são iguais. A Samsung relê `CP_CTRL_S` só para o log e não testa o APM; parar nesses dois casos é trava nossa.

### Teste da etapa 2

1. Aparelho frio, bateria acima de 30% e sem cabo USB. Instale **Modem, teste 2** pelo app.
2. No iOS, espere 2 minutos e veja se os botões de volume e de ligar respondem.
3. Volte pela Fox sem desligar antes, envie o log e instale **Kit 127 (voltar)**.
4. Se travar, segure Volume para baixo e o botão de ligar, entre na Fox e envie o log. Não repita o teste.
