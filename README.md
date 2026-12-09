# Notifications-admin

Notifications admin application.


## Upstream

This repo is a clone / modifed version of:
https://github.com/alphagov/notifications-admin


## Features of this application

 - Register and manage users
 - Create and manage services
 - Send batch emails and SMS by uploading a CSV
 - Show history of notifications


## Functional constraints

- We currently do not support sending of letters
- We currently do not receive a response if text messages were delivered or not


## First-time setup

[Brew is a package manager](https://brew.sh/) for OSX. The following command installs brew:
```shell
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

Languages needed
- Python 3.12
- [Node](https://nodejs.org/) 22.22.3
- [npm](https://www.npmjs.com/)

```shell
    brew install node
```

[NPM](npmjs.org) is Node's package management tool. `n` is a tool for managing
different versions of Node. The following installs `n` and uses the repo's pinned
version of Node.

```shell
    npm install -g n
    n 22.22.3
```


### Local installation instruction

For local AWS access, configure the `notify-staging` SSO profile in your host `~/.aws/config` before opening the devcontainer. The container mounts this configuration and keeps the SSO session cache in a persistent Docker volume. Remove `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` from your `.env`; local app startup uses `make aws-login` to authenticate and select the `notify-staging` profile. Rebuild and reopen the devcontainer after adding or changing the host profile.

On OS X:

1. Install PyEnv with Homebrew. This will preserve your sanity.

`brew install pyenv`

2. Install Python 3.12.7 or whatever is the latest

`pyenv install 3.12.7`

3. If you expect no conflicts, set `3.12.7` as you default

`pyenv global 3.12.7`

4. Ensure that version `3.12.7` is now the default by running

`python --version`

If it did not, add to your shell rc file. ex: `.bashrc` or `.zshrc`
```
eval "$(pyenv init --path)"
eval "$(pyenv init -)"
```
and open a new terminal.

If you are still not running Python 3.12.7 take a look here: https://github.com/pyenv/pyenv/issues/660

5. Install `poetry`:

`pip install poetry==1.3.2`

6. Restart your terminal and make your virtual environtment:

`mkvirtualenv -p ~/.pyenv/versions/3.12.7/bin/python notifications-admin`

7. You can now return to your environment any time by entering

`workon notifications-admin`

8. Find the appropriate env variables and copy them into the .env file. A sane set of defaults exists in `.env.example` in the root folder. If you are working for CDS you should use the ones in the LastPass folder. If using from lastPass and running the API locally, change API_HOST_NAME to point to your local machine

9. Install all dependencies

`pip3 install -r requirements.txt`

10. Generate the version file ?!?

`make generate-version-file`

11. Generate the translations

`make babel`

12. Install npm and build the assets

`npm install` followed by `npm run build`

13.  Run the service

`flask run -p 6012 --host=localhost`

14. To test

`pip3 install -r requirements_for_test.txt`

`make test`


## Rebuilding the frontend assets

If you want the front end assets to re-compile on changes, leave this running
in a separate terminal from the app

```shell
    npm run watch
```


## Updating application dependencies

`poetry.lock` file is generated from the `pyproject.toml` in order to pin
versions of all nested dependencies. If `pyproject.toml` has been changed (or
we want to update the unpinned nested dependencies) `poetry.lock` should be
regenerated with

```
poetry lock --no-update
```

`poetry.lock` should be committed alongside `pyproject.toml` changes.


## Working with static assets

When running locally static assets are served by Flask at http://localhost:6012/static/…

When running on preview, staging and production there’s a bit more to it:

![notify-static-after](https://user-images.githubusercontent.com/355079/50343595-6ea5de80-051f-11e9-85cf-2c20eb3cdefa.png)


## Translations

- Wrap your template text

```
<h1>{{ _('Hello') }}</h1>
```

- For form hints

Set a variable

```
 <div class="extra-tracking">
  {% set hint_txt = _('We’ll send you a security code by text message') %}
  {{textbox(form.mobile_number, width='3-4', hint=hint_txt) }}
 </div>
```

For forms

```
from flask_babel import _
```

Wrap your text

```
_('Your text here')
```

For JavaScript

```
// add your text to main_template
window.APP_PHRASES = {
  now: "{{ _('Now') }}",
}
```

```
// in your JS file
let now_txt = window.polyglot.t("now");
```

- Extract

Currently this is a manual step. Add a row to `fr.csv` in `app/translations/csv/` for each new string you have wrapped. The format is: `"wrapped string","translation"`. Make sure the wrapped string you are adding is unique.

- Compile

```bash
make babel
```

- Testing

Some typos in the `fr.csv` file might not be caught by `babel` but will lead to incorrect or missing French text in the app. To test for the kinds of typos we’ve encountered before, run:
```bash
make test-translations
```
Note that this make target is always run during our CI process and will fail if any problems are detected when pushing changes.

## Using Local Jinja for testing template changes

See the [notification-api](https://github.com/cds-snc/notification-api) README for detailed instructions.

Template files used in this repo: `sms_preview_template.jinja2, email_preview_template.jinja2`

Note: Tests may break if `USE_LOCAL_JINJA_TEMPLATES` is set to `True` in your .env


## Redis

You need a [redis](https://redis.io/) server running to use certain parts of Notify, such as the "go live" flow. To use redis, add `REDIS_ENABLED=1` to your .env file and run the following command:

```bash
redis-server
```

The final contact-form submission is limited to 3 API-bound submissions per rolling
5-minute window per client IP and, for signed-in users, per user ID. GET requests,
the first contact step, invalid forms, and rate-limited requests do not consume
the limit. API failures still consume a submission because the API was called.
Configure `CONTACT_RATE_LIMIT_COUNT` (default `3`) and
`CONTACT_RATE_LIMIT_WINDOW_SECONDS` (default `300`) to tune both limits.
The limiter uses the shared Redis backend and fails open with a warning if Redis
is disabled or unavailable. Requests exceeding either limit return HTTP 429
without calling the API.
Contact rate-limit integration tests start their own temporary Redis instance
and require `redis-server` on `PATH`; they are skipped if it is unavailable.

To test the contact flow without creating Freshdesk tickets or sending support
emails, set `TEST_RATE_LIMIT=true` in your development environment and restart
the app. This simulates a successful API call, displays the normal thank-you page,
and still consumes the configured rate limit. Redis must be enabled and available
(`REDIS_ENABLED=1`) to enforce the limit. Each simulated submission logs a warning
without message content. `TEST_RATE_LIMIT` defaults to `false`; leave it disabled
outside development so real support requests are sent.

Run the remote contact rate-limit check after deploying mock mode:

```bash
poetry run python scripts/check_contact_rate_limit.py \
  --base-url https://dev.notification.cdssandbox.xyz \
  --count 10 --email YOUR_TEST_EMAIL --confirm-test-mode
```

The base URL defaults to `https://dev.notification.cdssandbox.xyz`; override it
with `--base-url`. Match `--count` and `--window-seconds` (default `300`) to the
deployed configuration. Start with a fresh IP quota: wait a full window after
any previous contact submissions. The script sends `count + 1` final submissions,
checks the application's 429 error and message preservation, and confirms GET
and first-step routes still work. Add `--check-reset` to wait a full window and
verify another submission succeeds. It tests the anonymous per-IP limit; the
per-user limit is covered by the automated integration tests.
`--confirm-test-mode` acknowledges that you enabled `TEST_RATE_LIMIT=true` on the
server; the script cannot verify that setting remotely. Without mock mode, it
would create real support requests. A WAF block is reported as a failure, not
mistaken for a successful application-level rate-limit check.

## Testing

There are testing utilities available through the project.

### Trigger an exception on purpose

It is sometimes useful to trigger an exception for testing purposes (logger format,
multiline log behavior, etc.). To do so, you can hit the `_debug?key=DEBUG_KEY` endpoint.
The `DEBUG_KEY` should be defined in the environment's configuration, sourced at the
application' startup. When that endpoint is reached with the proper `DEBUG_KEY` secret,
a `500` HTTP error will be generated. When an incorrect or empty secret is provided, a classic '404'
not found error will get returned.

## Static resource build pipeline
```mermaid
graph LR
    subgraph tw[Tailwind]
        direction TB
        TW1[Compile CSS @imports]
        TW1 --> TW2[Remove unused CSS]
        TW2 --> TW3[Minify CSS]
    end

    subgraph js[Webpack / JS Pipeline]
        direction TB
        J0[style-loader: extract CSS from JS]
        J0 --> J1[babel-loader: Convert ES6+ to ES5]
        J1 --> J2[minification: Compress JS]
    end

    subgraph Gulp[Gulp]
        
        
        subgraph Assets
            direction TB
            E1[Copy Images] --> E2
            E2[Copy Fonts] --> E3
            E3[Copy Gov Assets]
        end
        
        subgraph JavaScript - all.min.js
            direction TB
            D1[Concatenate most internal js files] --> D2
            D2[Babel plugin] --> D3
            D3[Concatenate js from libs we depend on] --> D4
            D4[Minify] --> D5
            D5[Output to /static/javascripts/all.min.js]
        end
        
        subgraph JavaScript - indiviual components
            direction TB
            JS2[Babel plugin] --> JS4
            JS4[Minify using Uglify] --> JS5
            JS5[Output invidual files to /static/javascripts]
        end
        
        subgraph CSS
            direction TB
            C1[Minify using cleanCSS] --> C3
            C3[Output to /static/stylesheets/index.css]
        end
    end
    tw --> js --> Gulp
```

=======


# Notifications-admin

Application d'administration des notifications.

## Branche amont (_upstream_)

Ce dépôt Git est une version modifiée de :
https://github.com/alphagov/notifications-admin

## Caractéristiques de cette application

- Enregistrer et gérer les utilisateurs
- Créer et gérer des services
- Envoyer des courriels et des SMS par lots en téléversant un CSV
- Afficher l'historique des notifications

## Contraintes fonctionnelles

- Nous ne pouvons pas actuellement envoyer des lettres
- Nous ne pouvons pas savoir si les SMS ont été délivrés ou non

## Première mise en place

[Brew est un gestionnaire de paquets]((https://brew.sh/)) pour OSX. La commande suivante permet d'installer brew :
```shell
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
```

Langages nécessaires
- Python 3.12
- [Node](https://nodejs.org/) 22.22.3
- [npm](https://www.npmjs.com/)
```shell
brew install node
```

[NPM](npmjs.org) est l'outil de gestion des paquets de Node. `n` est un outil de gestion des
différentes versions de Node. Ce qui suit installe `n` et utilise la version de Node
épinglée pour ce dépôt.
```shell
npm install -g n
n 22.22.3
```

### Instruction d'installation locale

Sur macOS :

1. Installer PyEnv avec Homebrew. Cela vous permettra de préserver votre santé mentale.

`brew install pyenv`

1. Installez Python 3.12.7 ou la dernière version

`pyenv install 3.12.7`

3. Si vous n'attendez aucun conflit, mettez `3.12.7` comme valeur par défaut

`pyenv global 3.12.7`

4. Assurez-vous que la version 3.12.7 est maintenant la version par défaut en exécutant

`python --version`

Si ce n’est pas le cas, ajoutez les lignes suivantes à votre fichier shell rc. ex : `.bashrc` ou `.zshrc`
```
eval "$(pyenv init --path)"
eval "$(pyenv init -)"
```
et ouvrez un nouveau terminal.
Si vous n’utilisez toujours pas Python 3.12.7, jetez un coup d’œil ici : https://github.com/pyenv/pyenv/issues/660

5. Installez `virtualenv` :

`pip install virtualenvwrapper`

6. Ajoutez ce qui suit à votre `.bashrc` ou `.zshrc`

```
export WORKON_HOME=$HOME/.virtualenvs
export PROJECT_HOME=$HOME/Devel
source ~/.pyenv/versions/3.12.7/bin/virtualenvwrapper.sh
```

7. Redémarrez votre terminal et créez votre environnement virtuel :

`mkvirtualenv -p ~/.pyenv/versions/3.12.7/bin/python notifications-admin`

8. Vous pouvez maintenant retourner dans votre environnement à tout moment en entrant

`workon notifications-admin`

9. Trouvez les variables env appropriées et copiez-les dans le fichier .env. Un ensemble de valeurs par défaut existe dans le fichier `.env.example` à la racine ou vous pouvez utiliser celles du dossier LastPass. Si vous utilisez celles de LastPass et que vous exécutez l'API localement, modifiez `API_HOST_NAME` pour qu'elle pointe vers votre machine locale

10. Installer toutes les dépendances

`pip3 install -r requirements.txt`

11. Générer le fichier de version

`make generate-version-file`

12. Générer les traductions

`make babel`

13. Installer les dépendances npm et construire les actifs

`npm install` suivi de `npm run build`.

14.  Démarrer le service

`flask run -p 6012 --host=localhost`.

15. Pour tester

`pip3 install -r requirements_for_test.txt`

`make test`

## Reconstruire les fichiers CSS et JS du frontend

Si vous souhaitez que les fichier JS et CSS soient recompilés en fonction des changements, laissez tourner cette fonction dans un terminal séparé de l'application
```shell
npm run watch
```

## Mise à jour des dépendances des applications

Le fichier `requirements.txt` est généré à partir du fichier `requirements-app.txt` afin d'épingler des versions de toutes les dépendances imbriquées. Si `requirements-app.txt` a été modifié (ou nous voulons mettre à jour les dépendances imbriquées non épinglées) `requirements.txt` devrait être régénérée avec

```
make freeze-requirements
```

Le fichier `requirements.txt` doit être ajouté en même temps que les modifications du fichier `requirements-app.txt`.


## Travailler avec des fichier statiques

Lorsque utilisé localement, les fichiers statiques sont servis par Flask à http://localhost:6012/static/...

Lorsque en production ou sur staging, c'est un peu plus compliqué:

![notify-static-after](https://user-images.githubusercontent.com/355079/50343595-6ea5de80-051f-11e9-85cf-2c20eb3cdefa.png)


## Traductions

- Le texte dans le code est en anglais
- Enveloppez votre texte avec `{{ }}`
- Les traductions sont dans `app/translations/csv/fr.csv`

```
<h1>{{ _('Hello') }}</h1>
```

- Pour des conseils sur les formulaires

Crée une variable

```
 <div class="extra-tracking">
  {% set hint_txt = _('We’ll send you a security code by text message') %}
  {{textbox(form.mobile_number, width='3-4', hint=hint_txt) }}
 </div>
```

Pour les formulaires

```
from flask_babel import _
```

Enveloppez votre texte
```
_("Votre texte ici")
```

Pour JavaScript

```
// ajoutez votre texte au main_template
window.APP_PHRASES = {
  now: "{{ _('Now') }}",
}
```

```
// dans vos fichier JS
let now_txt = window.polyglot.t("now") ;
```

- Extrait

Actuellement, il s'agit d'une étape manuelle. Ajoutez une ligne à `fr.csv` dans `app/translations/csv/` pour chaque nouvelle  de charactère que vous avez enveloppée. Le format est le suivant : `"Texte Anglais", "traduction"`. Assurez-vous que la chaîne enveloppée que vous ajoutez est unique.

- Compiler

```Bash
make babel
```

- Tester

Certaines erreurs de frappe dans le fichier `fr.csv` pourraient ne pas être détectées par `babel` mais entraîneraient des changements incorrects ou du texte manquant en français dans l’application. Pour tester contre ces types d’erreurs de frappe qu’on a vu dans le passé, exécutez :
```bash
make test-translations
```
Cette cible make est toujours exécutée pendant le processus d’intégration continue et échouera si des problèmes sont détectés lorsqu’on pousse le code.

## Utiliser Jinja localement pour tester les changements de modèles

Voir le dépôt [notification-api](https://github.com/cds-snc/notification-api) README pour des instructions détaillées.

Fichiers de modèles utilisés dans ce dépôt : `sms_preview_template.jinja2, email_preview_template.jinja2`

Note : les tests peuvent échouer si `USE_LOCAL_JINJA_TEMPLATES` est réglé sur `True` dans votre `.env`

## Tests

Il y a quelques utilitaires de tests qui sont disponibles dans le projet.

### Déclencher une erreur de façon intentionnelle

Il est quelques fois pratique de déclencher une erreur pour des buts de tests (format
du log, comportement multiligne du log, etc.). Pour se faire, vous pouvez accéder à l'URL
`_debug?key=DEBUG_KEY`. Le secret `DEBUG_KEY` devrait être défini dans la configuration
de l'environnement lors du démarrage de l'application. Quand cet URL sera accédé avec
le bon secret `DEBUG_KEY`, une erreur HTTP `500` sera générée. Sans ce secret ou avec
une valeur invalide, une erreur `404` de page non-trouvée sera alors produite.
