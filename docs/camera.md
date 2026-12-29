# Câmeras do S21 Ultra: mapa do hardware e plano

Estado em 2026-12-28: etapas 1 a 3 escritas (`0270` e `0272`, `s21cam=1`, `2` e `3`). O primeiro teste no aparelho (log 134,
kernel 622a4eb) leu o S2MPB02 e parou aí, porque a alimentação das câmeras estava desligada. O que está nas
tabelas foi lido no código, não medido. Desde o log 148: as duas teleobjetivas geram quadros; falta o receptor.

## O que há no aparelho

| Câmera | Sensor | I2C (endereço) | Reset | Relógio (26 MHz) | Receptor | Ligação |
|---|---|---|---|---|---|---|
| Principal | S5KHM3, 108 MP | hsi2c42, gpm4 (0x10) | gpm14-0 | CIS_CLK0, gpg1-0 | CSIS2 0x17050000 | C-PHY |
| Frontal | S5KGH1, 40 MP | hsi2c40, gpm2 (0x10) | gpp13-0 | CIS_CLK1, gpg1-1 | CSIS0 0x17030000 | C-PHY |
| Tele 3x | S5K3J1, 10 MP | hsi2c44, gpm6 (0x2D) | gpm19-0 | CIS_CLK0, gpg1-0 | CSIS3 0x17060000 | D-PHY |
| Tele 10x | S5K3J1, 10 MP | hsi2c45, gpm7 (0x2D) | gpm20-0 | CIS_CLK2, gpg1-2 | CSIS4 0x17070000 | D-PHY |
| Ultra-angular | IMX563, 12 MP | hsi2c43, gpm5 (0x10) | gpm21-0 | CIS_CLK3, gpg1-3 | CSIS1 0x17040000 | C-PHY |

Qual 3J1 é a de 3x e qual é a de 10x é dedução: `setfile_3j1_tele1` usa a saída TELEX3_LDO_EN, e `tele2` a TELEX10_LDO_EN.

Bancos de pinos: CMGP 0x14E30000 (gpmN em N x 0x20), PERIC1 0x10730000 (gpp11 +0x40, gpg1 +0xE0), PERIC0 0x10430000.

### Energia: S2MPB02 (0x59, hsi2c38, gpm0)
- LDOn = registrador 0x1D + n. Bit 7 liga; bits 6:0 = tensão a partir de 0,6 V, em passos de 12,5 mV (LDO1 a 5) ou 25 mV (6 a 18).
- BUCK2: 0x0D (bits 7:6 ligam) e 0x0E (0x90 = 1,3 V). Buck-boost: 0x0F e 0x10 (2,6 V + 12,5 mV por passo). O Android liga o buck-boost
  no início (`regulator-always-on`); no nosso iOS o log 134 mostrou o buck-boost desligado em 0x48 (3,5 V) e o BUCK2 desligado em 0x40 (0,8 V). O mesmo chip tem o flash (0x12 a 0x1D): não mexer.
- Teleobjetivas: BUCK2; analógica por um regulador externo (3x gpp11-2, 10x gpp11-0); E/S 1,8 V LDO6 (0x30); núcleo 1,05 V LDO4 (3x) ou
  LDO5 (10x) (0x24). A ordem da Samsung liga também foco e estabilizador (LDO13, 14, 16, 18, 7, 10, gpp11-1 e o LDO21 do S2MPS23).
  O driver os deixa desligados: para ler a identificação não deveriam fazer falta.

### Relógio do sensor (CMU_TOP 0x1A330000, + 4 x n)
Mux 0x1018 bit 0 (0 = oscilador de 26 MHz), divisor 0x1814 bits 4:0, porta 0x201C (bit 20 manual, bit 21 aberta), Q-channel 0x3004
(bit 0 em 0, bit 1 em 1). Ocupado = bit 16 do mux e do divisor.

### Receptor (usado por `s21cam=3`)
- Domínio CSIS: PMU 0x15861E80 bit 0 liga, 0x15861E84 bit 0 confirma. Depois vêm uma chamada ao EL3 (`SMC_CMD_PREAPRE_PD_ONOFF`, endereço
  0x17010204) e a volta da S2MPU pelo hipervisor. Sem isso o DMA não deve funcionar.
- Relógio: CMU_TOP mux 0x104C e divisor 0x1848 (bits 3:0), depois CMU_CSIS 0x17000600 bit 4 (0 = oscilador), divisor do barramento de
  registradores 0x17001800, Q-channel 0x170031B4 (CSIS3) e 0x170031B8 (CSIS4). 4 vias a 1807 Mbps em RAW10 pedem pelo menos 181 MHz.
- PHY: isolamento no PMU 0x710, reset em 0x17020500 (bit 3 para CSIS3), CSIS3 em 0x170A2B00, CSIS4 em 0x170A3300. Alimentação: LDO13
  (0,85 V) e LDO19 (1,8 V) do S2MPS23. `is-hw-csi-v5_4` (PABLO 9.1.0); o S20 usa a v5_3.
- DMA: 0x17099000, 0x1709A000, 0x1709B000 e 0x1709C000 (cada um com quatro canais e um bloco comum em +0x400), entradas 0x17020420 a 0x1702042C.
- Modo mais simples das duas 3J1: 1824x1368 a 30 qps, RAW10, 4 vias, 1807 Mbps por via.

Fonte: kernel da Samsung para o SM-G998B (GPL-2.0), espelho Exy2100-LOS/android_kernel_samsung_p3s, commit
1c0a146d413e72d25404993f698e1b0160a31963: `p3s_eur_openx_w01_r22.dts` (revisões 0x16 a 0x20), `exynos2100.dts`, `s2mpb02-regulator.h`,
`cmucal-sfr.c`, `pinctrl-exynos-arm64.c`, `flexpmu_cal_local_exynos2100.h`. O código do driver é nosso. As
tabelas do 3J1 (`0272`) são da Samsung, GPL-2.0: origem, crédito e a ressalva sobre distribuir o kernel estão em `LICENSES/README.md`.

## Por que começar pelas teleobjetivas
O Jesvi-iOS (S20, Exynos 990) já usa o 3J1, como câmera frontal, e lá ele responde modelo 30A1, revisão A2. As duas teles usam D-PHY e o mesmo
sensor, então uma etapa serve para as duas. A principal (108 MP) e a frontal (40 MP) usam C-PHY e sensores sem driver em nenhum projeto lido.

## Etapas
1. **Identificação (`0270`, `S21CAM1`).** Liga uma tele por vez, lê o modelo e desfaz tudo. *Provada no log 148.*
2. **Tabelas e contador de quadros (`0272`, `S21CAM2`).** Carrega as tabelas do 3J1 e lê o contador do próprio sensor (registrador 0x0005),
   ainda sem receptor. *Provada no log 148: 30 quadros por segundo nas duas.*
3. **Receptor (`S21CAM3`).** Domínio CSIS, relógio, D-PHY e contador de quadros do CSIS (0x500), sem DMA. *Travou o aparelho no teste 4;
   refeita em passos, falta o aparelho.*
   No S20 esta foi a parte que mais demorou.
4. DMA e uma foto crua, conferida no computador.
5. `/dev/redwood-camera` e a parte do iOS (mediaserverd, app Câmera), com cor e exposição na CPU.
   A parte do iOS virá do DenialOfGravity/ios-redfin (96c45b3, MIT): mesma interface, no iOS 16.7.16, com ganchos por classe e método em vez de
   endereços do 16.5. O dono disse sim em 2026-12-28. Comparação em `docs/namios-comparacao-p3s.md`, PR 138 do S21-baremetal.
   Já pronto para esta etapa: o giro da prévia (`0273`, abaixo).
6. Foco e estabilizador; depois ultra-angular, principal e frontal, cada uma com driver próprio.

## O que o log 134 mostrou (2026-12-27, `camera-1.zip`)
- `S2MPB02 00: 00 00 df ...`: o I2C por software funciona e o chip responde, então o SCL é mesmo o pino 0 do barramento gpm0.
- `the camera supply (BB 18) is off, stopping here`: o driver esperava a alimentação já ligada, como no Android, e parou como previsto.
- `CSIS domain 1/1`: o domínio do receptor já está ligado no início; a etapa 3 não precisa ligá-lo, só abri-lo pelo EL3.
- Corrigido depois: o driver liga o buck-boost sem mudar a tensão dele (só entre 3,4 e 3,6 V), põe o BUCK2 em 1,3 V e no fim devolve os dois.

## O que o log 137 mostrou (2026-12-28, `camera-2.zip`)
- `rail 0f did not turn on (18 -> da)`: o buck-boost ligou. O driver escreveu D8 e leu DA: o chip acende sozinho o bit 1 (dedução: aviso de tensão
  boa), e a conferência exigia o valor exato. O driver desfez tudo e parou; nenhum sensor foi ligado. Máxima de 86 °C, sem queda.
- Corrigido: nos bucks os bits 1:0 não entram na conferência. Para não perder outro teste por excesso de cuidado, o driver também aceita pinos em
  0xF (entrada de interrupção), usa o resistor interno se o I2C do sensor não subir sozinho, e aceita qualquer receptor versão 5.

## O que o log 148 mostrou (2026-12-28, `camera-3.zip`)
- As duas teles respondem: `model 30a1 rev a2 = S5K3J1`. Energia, relógio, reset e I2C estão certos.
- As duas geram quadros, com a partida da Samsung (`start 0`): 17 ou 18 em 600 ms, quatro medidas, nenhuma leitura perdida. São 30 por segundo.
- O CSIS abriu pelo EL3, o relógio mudou e a versão do receptor foi lida, sem queda: nada disso estava provado antes.
- `PHY supply 50 is at c6`: o LDO13 já vem ligado, em 0,80 V (0,725 V + 6 x 12,5 mV). O driver só aceitava de 0,825 a 0,875 V, pelo nome
  `vdd_0p85` da Samsung, e não ligou o receptor. A árvore da Samsung permite de 0,725 a 1,3 V e não fixa valor.
  O driver da PHY da Samsung (`hardware/phy-exynos-mipi.c`) só liga o regulador, nunca escolhe a tensão: o Android deve usar os mesmos 0,80 V (dedução).
- Corrigido (`claude/camera-4`): LDO13 de 0,775 a 0,875 V e LDO19 de 1,7 a 1,9 V, sem nunca escrever tensão; os dois valores vão para o log.
- Novo: se um receptor ligar e não vir nenhum quadro, o driver repete aquela tele com o outro (CSIS3 e CSIS4), por garantia. A árvore do p3s
  confirma a ligação: `is_sensor2` (id 2, `setfile_3j1_tele1`) usa o CSIS3, e `is_sensor3` (id 3, `tele2`) usa o CSIS4.
- Temperatura: 86 °C no instante do teste, 88 °C no máximo do trecho guardado. O teste terminou e o iOS seguiu até o desligamento normal.

## O que o log 150 mostrou (2026-12-28, `camera-4.zip`)
O aparelho travou e só voltou com o reinício forçado (relato do dono).
- O log não tem nenhuma linha `cam:`. Ele é da partida seguinte: `rst_stat 80010000`, e não o `40000000` de um reinício normal, e termina aos 26 s
  com o atalho para a Fox. Cada partida do iOS recomeça o anel de log, então as linhas da partida que travou se perderam.
- **Provado:** houve um reinício forçado antes dessa partida. **Não provado:** em que passo o aparelho parou, nem se foi um travamento do
  barramento ou uma queda do kernel (o texto de uma queda também não ia para o log).
- **Suspeita forte (dedução):** o driver lia os registradores de polarização da PHY (0x170A1000) antes de tirar a PHY do isolamento (PMU 0x710,
  bit 0). O driver da Samsung nunca toca na PHY antes disso. Era o primeiro acesso à PHY, e tudo o que vem antes dele tinha passado no log 148.
- Corrigido (`claude/camera-5`): a ordem agora é a da Samsung, e o teste ficou protegido. Ver "Testar a etapa 3".

## O app Câmera não aparece no iOS
O app está na raiz (a lista `S21APPS117` traz "Camera"). O iOS o esconde quando o aparelho não declara câmera: o MobileGestalt procura
`IODeviceTree:/arm-io/isp` com `camera-rear` e `camera-front` (visto no ios-redfin, `tools/mkadt.py --camera`), e o nosso `mkadt.py` não cria esse nó.
Declarar isso agora só mostraria um app sem imagem; entra na etapa 5, quando houver quadros para entregar.

## Testar a etapa 1
Kernel com o `0270` e o argumento `s21cam=1` (`tools/swap_kernel.py ... --args "s21cam=1"`). Sem o argumento nada é tocado. Ligue, espere um
minuto sem usar a lanterna e colete o log. Procure `cam:`:

- `tele 3x: model 30a1 rev a2 = S5K3J1`: energia, relógio, reset e I2C certos. O mesmo para `tele 10x`.
- `no answer at 2d`: falta energia ou relógio; as linhas `S2MPB02 00:` mostram o estado do chip antes de mexer.
- `left alone`: algo já estava em uso ou com outra tensão, e o driver não mexeu.
- `NOT restored`: um regulador não voltou ao que era. Reinicie e mande o log.

## Testar a etapa 2
Mesmo kernel, com `s21cam=2`, que já inclui a etapa 1 (se der tempo só para um teste, use este). Para cada tele, depois da identificação:

1. Carrega a tabela global (366 entradas) e a de 1824x1368 a 30 qps (91), do conjunto B, o que a Samsung escolhe para o p3s.
2. Liga a transmissão como a Samsung faz nas duas teles deste aparelho ("sozinha", sem sincronizar com outra câmera).
3. Lê o contador por 0,6 s, desliga a transmissão e corta a energia. Se não contou nada, recarrega tudo e tenta uma vez a partida simples.

Linhas do log:
- `tables in, 1824x1368, 1431 lines a frame`: as tabelas foram aceitas.
- `start 0, 18 frames in 600 ms ... = streaming`: o sensor gera quadros. Esperado: perto de 18. `start 1` = só funcionou a partida simples.
- `NOT streaming` nas duas partidas: energia ou relógio insuficientes, ou o conjunto de tabelas não é o deste sensor.
- `table stopped at N of 366 (xxxx)`: o sensor parou de responder naquele registrador.
- `stream off not seen`: o contador não voltou a FF; a energia é cortada de qualquer forma.

A Samsung deixa a página 0x2000 selecionada antes de ligar a transmissão; o driver volta à 0x4000, onde o registrador 0x0100 fica. É uma
diferença proposital, ainda não provada. O sensor transmite por 0,6 s com o receptor do chip desligado; o Jesvi-iOS tem o mesmo teste para a
câmera traseira do S20.

Com `s21cam=1` ou `2` o driver só escreve nos registradores 0x0D a 0x0F e 0x21 a 0x23 do S2MPB02, nos quatro registradores de cada relógio e nos pinos da tabela, e devolve
os valores que leu. No sensor, só com `s21cam=2`, escreve as tabelas e os registradores 0x0118 e 0x0100. `tools/test_camera.py` confere isso com um PMIC, dois sensores e um
receptor simulados, inclusive com falhas; o receptor simulado falha se for tocado sem energia ou antes do EL3.

## Testar a etapa 3
Desde o `claude/camera-5`, `s21cam=3` liga e desliga os dois receptores primeiro com os sensores desligados. Só se um deles passar é que cada
tele é ligada com o seu receptor (e uma vez com o outro, se ele não vir nada). Se nenhum passar, o log diz `receivers alone: 0 of 2 came up`.

Os passos, na ordem do driver da Samsung:
1. `domain on`, `EL3 opens the domain`: nada do bloco é tocado antes disso.
2. `clock`: 331 MHz (PLL_SHARED4 / 2) e o barramento de registradores em 1/4 disso. `receiver version`: 5.4 e livre.
3. `PHY supplies`: LDO13 e LDO19 do S2MPS23, só se já estiverem na tensão esperada. `PHY isolation off`: PMU 0x710, com releitura.
4. `receiver reset`, `PHY held in reset`, `PHY first read`: o primeiro acesso à PHY, só leitura.
5. `PHY settings`, `PHY out of reset`: valores da Samsung, 4 vias, 1807 Mbps, settle 9.
6. `receiver settings`, `receiver on`, `receiver look`: RAW10, canal 0 = imagem 1824x1368, canal 1 = foco 1824x342.
7. No fim desfaz na ordem inversa e desliga o domínio, se foi ele que ligou.

As proteções:
- **Uma vez só.** `s21camrun=N` é o número do teste. Antes de tocar em qualquer coisa, o driver cria `/private/var/.s21cam-N`, uma linha de 128 bytes
  com o passo que vai começar. Se esse arquivo já existe, com qualquer conteúdo, até vazio ou estragado, o teste não roda, e o log mostra
  `already done once, not again. It got to: ...`. Vale também depois de um reinício forçado.
- **Onde fica.** É um arquivo comum da raiz do iOS (HFS+ com journal), e não uma escrita direta em bloco. A raiz ocupa os blocos 50544640 a 54738943 (de
  4 KiB) da `userdata` (sda34). O f2fs do Android foi encolhido e termina no bloco 50544634, medido em 2026-11-29
  (`docs/references/aparelho-p3s-20261129-raiz-teste.json` do s21-baremetal). O driver do UFS recusa, no nível mais baixo, toda escrita fora de
  `ufsmapw_lo=50544640` a `ufsmapw_hi=58933232` (`0152`). O bloco exato do arquivo é o HFS+ que escolhe, entre os livres.
- **Se a gravação falhar.** Cada linha é gravada, descarregada (fsync e F_FULLFSYNC), tirada da memória e relida do flash. Qualquer diferença ou erro
  aparece como `the file did not take it: part P, error E`. No primeiro passo, o teste não começa. No meio, o passo não é feito, o que já foi ligado é
  desfeito, e o teste acaba. O arquivo continua lá, então o teste não se repete. Não dá para reler o journal: se ele falhar calado e o aparelho
  reiniciar logo depois, o arquivo pode sumir, e o teste rodaria outra vez.
- **Um segundo processador vigia.** Durante cada passo que toca o bloco, outro núcleo espera com as interrupções desligadas. Se o passo não
  voltar em 15 ms, ele escreve `step N did not come back` e reinicia o aparelho direto na Fox, pelo mesmo caminho do atalho de volume (PMU 0x3C00),
  que preserva o log. Não cobre as chamadas ao EL3 e ao PMIC, que já passaram no log 148.
- **Queda do kernel.** `0274` cria um gancho no começo do panic, vazio fora do teste. Durante o teste ele escreve o texto da queda (`cam: panic: ...`) e
  faz o mesmo reinício.
- O que não está provado: que o reinício pela PMU funciona com um núcleo parado no barramento. Se não funcionar, resta o arquivo.

Linhas do log:
- `receiver up at 331 MHz`: domínio, EL3, relógio e PHY aceitaram a configuração.
- `N frames of the sensor's M ... = receiving`: a etapa deu certo. N deve ficar a um ou dois quadros de M.
- `= NO frame got in`: o sensor transmite e o receptor não vê. Olhar `int`: bits 16 a 23 (sincronismo por via) apontam settle ou vias; tudo zero
  aponta PHY isolada, sem energia ou CSIS trocado entre as duas teles.
- `= frames WITH errors`: depois de 200 ms ainda há erro. Bit 4 = relógio lento, 3 = configuração, 2 = ECC, 1 = CRC, 0 = tipo de dado não esperado; no
  segundo número, 40 e 20 = altura e largura diferentes, 10 e 08 = começo e fim de quadro perdidos. Os erros dos primeiros 200 ms são normais no início.
- `EL3 did not open the CSIS domain`: a chamada segura foi recusada; o domínio fica ligado e ocioso até reiniciar.
- `stopping: something was not put back`: a segunda tele não é testada. Reinicie e mande o log.

O que não está provado: o valor de reset dos divisores depois de ligar o domínio, 331 MHz com a tensão que o iOS deixa no bloco das câmeras, e a
abertura pelo EL3 a partir do nosso kernel (esta passou no log 148). Um acesso recusado pelo hardware nesse bloco derruba o kernel. Por isso esta
etapa fica separada da 2.

Compilado no run 52208725653 (88bc802), SHA-256 do kernel `5567944aee3b297b9bd6e52886b97dce15b69c0560db676822cb948ca1eebb23`. Ainda sem kit: espera o
log da etapa 2.

## Giro da imagem (`0273`)
A prévia da câmera pede ao conversor de imagem um quarto de volta (opções em +0x20: bit 0 vertical, bit 1 horizontal, bit 2 90 graus à
direita; 7 = 90 à esquerda). O nosso substituto copiava sem girar. Agora gira e espelha entre BGRA, 420v, 420f e w30r, com recorte e escala.
Fica ligado, porque pedidos sem esses bits seguem o caminho antigo; `s21turn=0` desliga. No log, `S21TURN` mostra os primeiros giros e o tempo.
Adaptado do ios-redfin (APSL 2.0, crédito em `LICENSES/README.md`). `tools/test_scaler_turn.py` confere todos os formatos. Não rodou no aparelho e não
está no `camera-1.zip`. Compilado no run 52205236371 (7a1165b), SHA-256 do kernel `70bbd231f2cc7ad5d2502d9eeabd9f3d23d3c4518b29293cbd9e583fc8841a26`.

## Kit de teste 1
`camera-1.zip`, entregue ao dono nos arquivos do projeto e não publicado: instala pelo app S21 Kits ("Escolher kit"), com `s21cam=2` e a volta
para o kit 126. Kernel do run 52198864374 (622a4eb), SHA-256 `2b3ad2f5310e0c5c834950f4e5121658d1b4921ff413731f7f26d1c886690b1c`; BOOT
`7759cc539469d961ed783071c9beeafd7b45b81ee4f1f78ee23d68cd8db5a011`. Rodou em 2026-12-27: log 134, acima.

## Kit de teste 2
`camera-2.zip`, nos arquivos do projeto e não publicado: `s21cam=3` e a volta para o kit 126. Kernel do run 52217348422 (22a0cd8), SHA-256
`f98921024d0ae263b7216e751ca1a946e9b8178e592115c24d5e664f45c2d914`; BOOT `51a15ed6babc44bcb0529e459c6e4826f6003a69ba7640ba224c77a8ecf59110`.
Rodou em 2026-12-28: log 137, acima.

## Kit de teste 3
`camera-3.zip`, entregue ao dono e não publicado: `s21cam=3` e a volta para o kit 126. Kernel do run 52221354103 (cba3826), SHA-256
`3d4f3b875f8f0272990f4fe7f569436768eb71617c86843eb98079382f098ff8`; BOOT `39865de9d337b4a364fa761fda583c2841e9dc82d2167808633c788cd0804e9b`; zip
`f1acbd641fec971c3ba803be74f42b015c77a596d636d64ae54cc60c1ebfa890`. Relido com o `Kit.java` do app. Rodou em 2026-12-28: log 148, acima.

## Kit de teste 4
`camera-4.zip`, entregue ao dono e não publicado: `s21cam=3` e a volta para o kit 126. Kernel do run 52394203013 (ec0f7ef), SHA-256
`9dd87a16a076ca2d6d6f92aa9fcb81ade8d5a80d79179d235f8d7b80bfd67fe9`; BOOT `8d9251ca4330c5ecf251303d846734f53673d5729312438ec4ad523aadaa7c5a`; zip
`c50b7ce0b801f81ca3d65e420618e0074b61cebd350ff1cecb7e1b8bd4a165d9`. Relido com o `Kit.java` do app. Rodou em 2026-12-28 e travou o aparelho: log 150, acima. Não repetir.

## Kit de teste 5
`camera-5.zip`, entregue ao dono e não publicado: `s21cam=3 s21camrun=5` e a volta para o kit 126. Kernel do run 52433737408 (2997257), SHA-256
`7d7d7e068c21385a8f96262a26a90afb7e1d87d9be24ab3cf02773879ce7fc45`; BOOT `42c3331b69445dc590e909c0ad06cb131e4e8389564e53ad548cf3a9d3d3400d`; zip
`942f528467b9dab78183be99dc637421173608cde819af11ea8630d44210048d`. Relido com o `Kit.java` do app. A linha de comando e o mapa do UFS são os do
kit 126. Ainda não rodou no aparelho. O kernel do run 52424230938 (f3a3ab0) não foi usado: aceitava uma gravação que falhasse calada.
Para repetir o teste em outro kit, use outro `s21camrun`.

Montagem: `tools/camera/make_kit.py` tira a BOOT do kit 126 do pacote anterior, põe o kernel e o argumento, escreve o guia e relê tudo.
`tools/test_camera_kit.py CAMERA-N.zip` confere o montador com um kernel inventado. O fluxo `camera-kernel` (run 52224358416) separa só o kernel em um
arquivo de cerca de 6 MB, para quando a sessão não alcança o servidor de artefatos do GitHub: o dono baixa e anexa.
