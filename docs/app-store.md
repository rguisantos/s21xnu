# App Store vazia no S21 Ultra

O sintoma no SM-G998B é uma loja que abre sem conteúdo. Para testar, separe a
busca pública, a abertura de uma ficha no aplicativo e a ação de obter um app.
Só a última etapa pode produzir evidência de download ou instalação.

## Teste no kit que já está em uso

1. Confira a data e a hora do aparelho e abra um site conhecido no Safari.
2. Sem iniciar sessão, abra a [capa da loja brasileira](https://apps.apple.com/br/iphone)
   e a [ficha do VLC](https://apps.apple.com/br/app/id650377962). Para cada uma,
   registre se o iOS ficou no Safari ou mudou para a App Store e o que apareceu.
3. Abra a App Store pelo ícone e procure VLC na aba Buscar. Registre se a tela
   fica em branco, mostra uma animação de carregamento ou exibe uma mensagem.
   Se a ficha já apareceu no app, registre se o botão Obter também apareceu.

### Comparação opcional pela API pública

A página [tools/store-catalog/index.html](../tools/store-catalog/index.html)
consulta a [Search API da Apple](https://performance-partners.apple.com/search-api)
diretamente no navegador. O computador entrega apenas o HTML. Em uma rede local
de confiança, execute na raiz do repositório, substituindo o endereço de exemplo
pelo IP local do computador.

```sh
python3 -m http.server 8067 --bind 192.168.1.10 --directory tools/store-catalog
```

No Safari do S21, abra `http://192.168.1.10:8067/` com o mesmo IP, toque em
**Buscar** e teste VLC e Firefox. Encerre o servidor com Ctrl+C. Não sirva
a raiz do repositório. O arquivo também funciona aberto em um navegador que
execute JavaScript local. A visualização de arquivos do GitHub mostra o código.

A consulta sai só ao tocar no botão. O termo vai para `itunes.apple.com`.
O retorno da consulta entre domínios roda em um iframe isolado. Os links são
montados com o identificador numérico em `apps.apple.com/br/app/`. A página
compara o mínimo de iOS publicado com 16.7.16. Ela não verifica a CPU, recursos
de hardware, a disponibilidade de builds antigas ou a elegibilidade da conta.

| Observação | O que verificar em seguida |
| --- | --- |
| Sites normais também falham | Relógio, conexão Wi-Fi e [orientações de conectividade da Apple](https://support.apple.com/pt-br/108093). |
| Só a consulta da API falhou | Testar os dois links diretos. O navegador ou a rede pode bloquear o callback. |
| A busca pública responde, o app fica vazio | Comparar a ficha aberta por link com a aba Buscar dentro do app. A API pública usa um caminho diferente. |
| A ficha abre no app e a capa fica vazia | Investigar o carregamento da capa. A ficha já demonstra que o app consegue exibir parte do catálogo. |
| A ficha abre e Obter falha | Registrar a etapa e o texto do erro. Tratar login, download, instalação e primeira abertura separadamente. |

## Coleta opcional do XNU

O patch `0145-s21-store-catalog.patch` usa os arquivos C gerados pelos scripts
0111 e 0141 antes da aplicação dos patches. A numeração fica disponível nas
árvores testadas. O script 0145 do scaler é independente e permanece intacto.
Para testar em outro ramo, use só o commit do diagnóstico `5cb7ca2` e a
ferramenta de leitura desta PR. Preserve o kernel, os drivers e os argumentos
do kit atual como base. Não substitua um kit recente pela imagem antiga da main.

A opção vem desligada. Numa compilação de teste desse patch, inclua
`s21store=1` na linha de boot. O amostrador `sweetcputop` precisa estar ativo
e usa 20 segundos por padrão. Não é preciso aumentar a frequência.

- No início do boot, espere pelo menos um intervalo com a rede conectada e
  a App Store fechada. Abra a loja pelo ícone e aguarde dois intervalos.
- Para isolar a tentativa nativa, faça o teste do Safari em outro boot.
  Volte pela recuperação normal do kit para guardar a leitura final em pmsg.
- Use o log de **um** boot e guarde o arquivo bruto em local privado.
  Para voltar ao comportamento normal, retire `s21store=1`.

```sh
python3 tools/s21_store_report.py /caminho/privado/xnu-log.txt
```

Em kits anteriores, o leitor reconhece atividade da App Store no monitor de
CPU e conversões de imagem concluídas ou com falha. Remove repetições de
uma mesma transferência e não atribui uma imagem ao catálogo.

### Como interpretar S21STORE1

| Grupo | Processos considerados |
| --- | --- |
| ui | AppStore |
| service | appstored, itunesstored, storekitd |
| media | amsengagementd |
| shared | nsurlsessiond, compartilhado entre apps |
| install | installd e, na varredura de processos, installcoordinationd |

O monitor observa presença antes de selecionar os seis maiores consumidores
de CPU. `n` identifica a passagem, `live` a presença na última passagem e
`seen` a presença em alguma passagem. Um processo breve pode não aparecer.
As primeiras 60 passagens emitem amostras na primeira leitura, nas mudanças
de presença e enquanto a interface está presente. A recuperação guarda
totais mesmo depois desse limite. O buffer circular pode perder a referência
inicial. O leitor usa a última leitura completa e prefere `final` em empate.

Os contadores de TCP são cumulativos, por último nome associado ao socket.
`try` conta a passagem por tcp_usr_connect_common, `up` a transição de
SYN_SENT para ESTABLISHED, `reject` os erros iniciais exceto EINPROGRESS e
EALREADY e `closeerr` o erro ainda pendente ao fechar. `errno` guarda o
último erro observado no grupo. Um erro já consumido pode não aparecer.
São eventos independentes. Não some tentativas e conexões nem calcule uma
taxa de sucesso a partir deles.

A comparação usa a última amostra completa anterior à detecção da interface,
quando disponível. Mesmo nessa janela pode haver atividade em segundo plano.
O nome de socket é curto, pode mudar e não identifica uma requisição. A
coleta não registra IPs, URLs, conteúdo ou dados da conta. Não captura QUIC,
conexões já abertas, DNS, TLS ou status HTTP. Só a comparação com o que foi
visto na tela permite decidir onde investigar em seguida.

## Validação de desenvolvimento

```sh
python3 tools/test_store_catalog.py
python3 tools/test_store_report.py
# O teste abaixo usa Playwright com WebKit e respostas simuladas.
python3 tools/test_store_web.py
```

O fluxo `S21 Store checks` verifica também a aplicação no XNU 8796.141.3.
A compilação completa do kernel é uma etapa separada do fluxo `xnu`.
