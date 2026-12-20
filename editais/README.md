# Editais Two-Way (página com senha)

`index.html` é o radar de editais da Two-Way, **criptografado** com StatiCrypt (AES-256, chave derivada da senha com
PBKDF2). Quem abre https://amarigo.github.io/segredos-abertos/editais/ vê só o pedido de senha; o conteúdo só aparece
no navegador de quem digita a senha certa. A senha nunca entra no repositório.

A página é gerada fora daqui (repositório privado `amarigo/editais-two-way`) e trocada todo dia pela rotina de
atualização dos editais. Não edite este arquivo à mão.

Publicação: o workflow `terras-raras.yml` põe esta página no ar a cada push que mexa em `editais/`, e o
"Dados e site" a copia junto com o resto do site.
