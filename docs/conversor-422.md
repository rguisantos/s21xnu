# Conversor de imagem do Safari no S21 Ultra (`0290`, `S21CONV1`)

Estado em 29/12/2026: escrito e testado no computador. **Nada disto rodou no aparelho.** Ramo `claude/conversor-422`, sobre `claude/audio-mudo`.

Kernel compilado na run 52629111427 (commit c53f51e): SHA-256 `f93ac34e5d91ee0afec4a85fffbc85361c6c58da8eb7130ab060828e26157b67`.

Pacote `conversor-1.zip`: SHA-256 `683d4f62828cc48ac04395f0160b6d20e9215978c34339aef7b5202d2582c817`. Imagem `85794827c6d1f85c…`, volta ao Kit 128 `e5c642605c85832b…`.

## O que os logs mostram

Os dez pedidos do Safari no log 157 foram recusados, todos com o mesmo motivo: `format BGRA(0 planes, bpe 4) -> 422f(2 planes, bpe 4) not handled`. O contador vai
de 1 a 10, então não há outro no meio. O mesmo aparece nos logs 139, 142 e 144. Nenhum outro formato foi recusado em nenhum dos 26 logs guardados.

O tamanho **não** está no log. A linha `req ... dst 787x1705` mostra o tamanho da conversão anterior, por um defeito nosso: no log 139 ela diz `94x203`, que é a
miniatura do SpringBoard logo antes. O `0290` corrige isso.

As outras palavras do pedido (`008` a `01c`) são a função que o Safari quer que seja chamada no fim e os dois valores dela.

## O que é esse pedido

No WebKit aberto da mesma época (`WKWebViewIOS.mm`, `_takeViewSnapshot`; `IOSurface.mm`, `convertToFormat`), o Safari tira uma foto da página ao sair dela e a
converte para `422f`. É a imagem que aparece por baixo quando se arrasta da borda para voltar. Ele guarda a foto **só quando recebe o aviso de fim**.

Faltavam, então, duas coisas, e a segunda não aparece no log:

1. **O formato.** O conversor só tratava BGRA, w30r, 420v e 420f.
2. **O aviso.** O pedido para registrar a porta de avisos era respondido com "não suportado", e nenhum aviso era enviado, nem nas conversões que davam certo.
   Só ensinar o formato não mudaria nada na tela. Pelo código do WebKit, cada foto sem aviso também fica esquecida na memória do Safari.

Dedução, a confirmar no aparelho: hoje, ao arrastar para voltar, a página de baixo aparece em branco.

**App Store.** Nada liga estas falhas à ficha vazia do app. Este kit não é um teste dela, e a PR 12 segue separada.

## O que muda

| Parte | Como |
|---|---|
| `422f` e `422v` | YCbCr de 8 bits em dois planos, faixa completa (0 a 255) no `f` e de vídeo (16 a 235) no `v`. Uma linha de cor para **cada** linha, e não uma para duas como no `420f`. BT.601, igual ao `420f` que já existia. A cor de cada par é a média dos dois pixels |
| Planos | O WebKit descreve o plano de cor com a largura inteira e um byte por elemento; o CoreVideo, com metade e dois bytes. Os dois são aceitos. A regra do 4:2:0 (linha de cor >= 2 x largura) teria recusado o do WebKit |
| Largura ímpar | Importa: a tela tem 1125 pixels. O último par tem um pixel só, e a linha precisa de 1126 bytes. Se não houver lugar, o pedido é recusado |
| Aviso | `registerNotificationPort` guarda a porta; no fim, `sendAsyncResult64` com a função, o valor e o segundo valor do pedido. Nada é enviado em pedido recusado, nem com o bit `SkipAsyncCallback` |
| Segurança | Superfície de dois planos com linha de luz menor que a largura, ou sem nenhum pixel, passa a ser recusada. Antes seria lida além do fim |

`s21sc422=`: 1 só o formato, 2 só o aviso, 0 como antes. Sem o argumento, os dois.

O formato do pedido e do aviso vem de notas públicas sobre o iOS 16.7.16 (Nik300/viva-gpu, `docs/ABI-IOSURFACEACCELERATOR.md`, só os fatos) e bate com as palavras dos
nossos logs. Os drivers de outros três ports avisam do mesmo jeito. Nenhum código foi copiado.

## Por que esta base

`claude/audio-mudo` é o Kit 128 com a saída de áudio, a mesma base dos kits de calor, e foi com ele que o log 142 mostrou estas mesmas falhas. O antes e depois
fica só com esta mudança. O preço é não ter as correções de calor: o teste é curto. O `0290` também se aplica, sem mudança, sobre `calor-1` (kit 4), `alto-falante-som-2`,
`kit130-duet`, `video-mfc-2`, `kit-modem` e o ramo da PR 12. Em `camera-5` não se aplica: o `0273` mexe no mesmo trecho.

## Testes no computador

`python3 tools/test_conversor.py` monta o conversor a partir dos próprios patches e o compila com o verificador de memória:

- 140.608 cores em cada faixa contra a fórmula do BT.601: erro máximo de 1 em 255. Cinzas sem tinta.
- Planos: cor em cada linha, média do par, Cb antes de Cr.
- 792 imagens de 1 a 33 pixels de largura e 800 recortes, com linhas de vários comprimentos: nada escrito fora do lugar.
- 1125 x 2436 no formato que o WebKit descreve.
- 60.000 superfícies de formas ao acaso: convertidas ou recusadas, sempre dentro da memória.
- BGRA, 420f, 420v e w30r: 1.600 conversões idênticas, byte a byte, às de antes.
- O pedido do Safari com as palavras do log 157: um aviso, com os três valores certos.

Trocar Cb por Cr, usar a linha de cor do 4:2:0, a faixa errada, esquecer o último par ou mandar o valor errado no aviso: cada um desses erros, posto de propósito, foi pego.

Não testado, porque só o aparelho mostra: como o CoreAnimation desenha uma superfície `422f` com a nossa GPU, e o tempo da conversão (o log diz).

## No aparelho

1. `python3 tools/pack_conversor.py kit128.zip kernel-RUN.zip conversor-1.zip --sha HASH`
2. App S21 Kits, "Conversor do Safari (422f)". No Safari, abrir uma página com fotos, tocar em dois links, arrastar devagar da borda esquerda e parar no meio.

| No log | Quer dizer |
|---|---|
| `crash:conv S21CONV1 #1 MobileSafari BGRA ... -> 422f ..., N us, caller told` | Converteu e avisou. `crash:` é só o espaço do log que não se perde |
| `CALLER NOT TOLD` | Converteu, sem porta ou com erro no envio (o número diz qual) |
| `fb scaler xfer ... FAILED` | Ainda recusa alguma coisa |

Página certa por baixo: resolvido. Em branco com `caller told`: a foto chega ao Safari e o desenho a ignora; o próximo passo é o caminho do CoreAnimation. Cores trocadas: matriz ou ordem.

## Riscos

É a primeira vez que o CoreAnimation daqui recebe uma superfície `422f`. O `backboardd` pode cair (a tela volta ao bloqueio) ou desenhar errado. Android, recovery, modem
e a raiz do iOS não são tocados. A volta é "Kit 128 (voltar)", no mesmo zip.

## Resultado no aparelho (log 159, 29/12/2026, 19:17): passou

- Oito conversões ou mais (o log mostra da 1 à 6 e a 8), todas 1125x2436, BGRA para 422f, todas com `caller told (0)`. Nenhuma transferência falhou.
- Romário viu a página de trás com as cores certas ao arrastar para voltar.
- 30,6 a 31,6 ms por conversão, na CPU, com o aparelho quente e os núcleos limitados.
- `backboardd` e o Safari não caíram. Dois processos do WebKit foram encerrados: o 323 por SIGKILL e o 312 por passar do seu limite de memória. As conversões rodam no MobileSafari, não neles; não há ligação provada, e isso não aparece nos logs anteriores.
- Sem as correções de calor, o aparelho chegou a 95 C e o limite de segurança dos núcleos entrou.
