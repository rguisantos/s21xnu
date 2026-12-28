# Vídeo pelo decodificador do chip (MFC do Exynos 2100)

Estado em 28/12/2026: etapas 1 e 2 passaram no aparelho (log 138). As etapas 3 e 4 ainda não rodaram: no log 139 faltava o
firmware em `/usr/bin/mfc_fw.bin`. **Ainda não se sabe se o chip decodifica.** O iOS também não usa nada disto ainda. Sem `s21mfc=` na linha de boot o kernel não toca no bloco.

## O que foi descoberto

- O chip tem dois núcleos MFC, versão `1500010c` e `1500010d`. Usamos só o primeiro.
- O driver do Scion para o Galaxy S9 (Exynos 9810, MFC v10) usa 56 registradores na sessão de decodificação. Comparados por
  nome com o cabeçalho da Samsung para o Exynos 2100, os 56 têm o mesmo endereço, e as opções de início batem. É um bom
  sinal, não uma prova: o firmware é outro.
- O Scion tem duas partes para o lado do iOS: a do 16.5 (`userland/src/mfc_decoder.c`, que registra decodificadores no
  VideoToolbox dentro do `mediaserverd`) e a do 27. A do 16.5 é a que interessa ao nosso 16.7.16. Segundo a documentação deles, a etapa
  final da linha 16.5 não tem registro de teste em aparelho; a do iOS 27 rodou H.264 e HEVC até 1080p no S9.
- Codecs que o iOS entregaria ao chip: H.264 e HEVC. VP9 e AV1 não passam por esse caminho no Safari. Vídeo protegido (DRM) fica
  de fora.

## O que muda do S9 para o S21 Ultra

| Assunto | S9 | S21 Ultra |
| --- | --- | --- |
| Registradores do MFC | `0x178D0000` | `0x186D0000`, interrupção SPI 428 |
| Energia | PMU `0x14064068` | PMU `0x15860000` + `0x2780`, estado em `+0x2784` |
| Relógio | CMU_MFC `0x17800000` | CMU_MFC0 `0x18600000`; origem em CMU_TOP `0x1A330000` (`0x10B8`, `0x18B0`, `0x20BC`) |
| SysMMU | `0x17880000`, `0x178A0000` | v8, `0x18670000`, `0x186A0000` |
| Firmware | carregado sem conferência | assinatura conferida pelo hipervisor: HVC `0xC6000110`, depois `0xC6000102`, subsistema 2 |
| Religar a energia | SMC `0x82000410` (`0x17810204`) | SMC `0x82000410` (`0x18610204`) e HVC `0xC6000108` |
| Memória | 128 MB reservados pelo carregador | `0xA0000000`, RAM que o Android usa e o XNU não |

Fontes: kernel GPL da Samsung em `GoRhanHee/android_kernel_samsung_exynos2100_o1s` (5fdc9b765eb3, é o do S21, mesmo chip) e
`Scion-Project/scion-kernel`. Do kernel da Samsung só foram usados fatos (endereços, valores, ordem). Do Scion entraram, sem
mudança e com o sim do Romário de 28/12/2026, a sessão de decodificação e os vídeos de teste (`0259`, licença MIT-0, em
`xnu/patches/THIRD_PARTY_SCION.md`).

## O que o kernel faz agora (`0259` a `0261`)

`s21mfc=N` vai até a etapa N, 25 segundos depois de a raiz montar. Uma etapa que falha encerra tudo até o próximo boot, e o
vídeo continua por software.

1. **Olhar:** lê o estado da energia e do relógio. Não escreve nada.
2. **Ligar o bloco:** energia, proteção de barramento, relógio; lê os registradores do MFC e dos SysMMUs.
3. **Firmware:** lê `/usr/bin/mfc_fw.bin`, pede ao hipervisor que confira a assinatura, liga o processador do bloco e espera a resposta.
   Sem o arquivo, a etapa 2 ainda roda e a 3 é dada como parada.
4. **Decodificar:** passa pelo chip dois vídeos curtos embutidos no kernel, um H.264 e um HEVC, de seis quadros de 176x144. Cada
   quadro tem o CRC-32 comparado com o que o ffmpeg produz. As tabelas de CRC foram refeitas aqui com o ffmpeg e batem.

No log, procure `mfc: S21MFC`. O resultado esperado da etapa 3 é `S21MFC 3 PASS: the firmware runs`, com a data do firmware. O da etapa 4 são
duas linhas: `S21MFC 4 H.264 PASS: 6 of 6 frames right` e a mesma para HEVC. O HEVC desse teste ainda não tinha rodado em aparelho nem no Scion
quando a tabela deles foi escrita, então uma falha só no HEVC não condena o H.264.

## Testes no aparelho

- **Log 138, `s21mfc=2`, 28/12/2026:** passou, sem travar. O domínio de energia já estava ligado no boot (`conf 1 status 1`), então as chamadas para
  religar a proteção não foram usadas. Relógio de CMU_TOP com divisor 3. Os dois SysMMUs respondem versão `80200001` e estão desligados (`ctrl 24`,
  bits 0 e 1 zerados). O processador do MFC está parado; os registradores de versão mostram lixo de memória, porque nenhum firmware rodou.
- **Log 139, `s21mfc=4`:** `no /usr/bin/mfc_fw.bin (2)`. O bloco foi ligado de novo sem problema e o teste parou ali, como previsto. O começo do
  boot, onde aparecem as linhas `drop:`, não coube no log, então ele não diz se o arquivo entrou no pacote.

## Riscos do teste

- Ler um registrador de um bloco sem relógio trava o aparelho e causa reinício. Por isso a etapa 2 confirma a energia antes.
- Que `0xA0000000` está livre vem do mapa de memória do Android e do Wi-Fi, que usa `0x92400000` do mesmo modo. Não foi testado.
- O hipervisor pode deixar o firmware rodar e mesmo assim barrar o acesso do bloco à memória da sessão. Nesse caso a etapa 4 para sem
  resposta, desliga o processador do bloco e registra.
- Se o domínio estava desligado, o hipervisor pode recusar devolver a proteção que nunca foi guardada. O driver para e registra.

## O que falta

1. No aparelho: `s21mfc=2` e, se for bem, `s21mfc=4`, que passa também pela etapa 3. Kernel compilado na run 52202170988 (SHA-256
   `b264bb40d7b6bad7da040417a3fd010bc81efc24dddd5fcdda100e1b6b81aed1`); o kit `video-chip-1.zip` traz as duas BOOTs e a ferramenta do firmware.
2. Antes do `4`, levar o firmware à raiz do iOS. Ele é da Samsung e não vai para o git: sai do próprio Android do aparelho
   (`/vendor/firmware/mfc_fw.bin`). A ferramenta é `lab/s21xnu-p3s/video/mfc_drop_add.py` do S21-baremetal (ramo `claude/kit-video`).
3. Criar o dispositivo para o `mediaserverd` e registrar o decodificador no VideoToolbox do iOS 16, com o código do Scion.
4. Entregar os quadros direto em superfícies do iOS, sem cópia, e ligar a interrupção no lugar da espera.

### Para a etapa do VideoToolbox (informação de outro estudo, não conferida aqui)

- No iOS 16.7.16 (20H392), o projeto ios-redfin carrega o decodificador sem injeção, como
  `/System/Library/VideoDecoders/ExampleIPB.videodecoder`, que exporta `ExampleIPBDecoderRegister`. O `mfc_decoder.c` do Scion poderia entrar assim.
- O Safari manda um quadro e espera a resposta: o decodificador precisa trabalhar em ordem de decodificação (o `0260` já pede isso).
- Uma segunda sessão deve ser recusada na criação, para o iOS cair no decodificador por software.
- Fonte: `docs/namios-comparacao-p3s.md`, PR 138 do S21-baremetal. O Romário disse sim em 28/12/2026 aos testes
  `vtdecode` e `avplay` do NamiOS (MIT, com créditos).

## Teste no computador

`python3 tools/test_mfc.py` compila o código do kernel contra um chip simulado: 26 casos, com a ordem dos passos e cada falha.
O chip simulado não decodifica: ele confere o que recebe e devolve quadros feitos para ter o CRC certo, ou errado de propósito. O teste também confere que
os arquivos do Scion são os originais, pelo SHA-256.
