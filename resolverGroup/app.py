# Main Flask backend for the resolver groups dashboard.
# It keeps the database models, starting V2 data, search and add/edit/delete routes
# in one place. Its a little big, but for this project its still easier to follow.

from __future__ import annotations

import os
from flask import Flask, flash, redirect, render_template, request, url_for
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, or_, text
from dotenv import load_dotenv

# Load local .env values before Flask reads database/debug settings.
# Makes local setup easier without hardcoding passwords etc in the code.
load_dotenv()

# Created here, but connected to the actual Flask app later in create_app().
db = SQLAlchemy()


# Main DB model. Most fields are stored as plain text because they are edited
# directly from the modal, then small helpers below prepare them for the UI.
class ResolverGroup(db.Model):
    __tablename__ = "resolver_groups"

    # Basic resolver identity. Name is unique because duplicate resolver names
    # would be pretty confusing in search and escalation.
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False, unique=True, index=True)
    version = db.Column(db.String(10), nullable=False, default="V2", index=True)
    team = db.Column(db.String(120), nullable=False, default="General", index=True)
    description = db.Column(db.String(255), nullable=False, default="")

    # People/contact data. Keeping these as simple fields makes editing from
    # the modal straightforward, no seperate contacts table needed for now.
    primary_name = db.Column(db.String(120), nullable=False, default="")
    primary_role = db.Column(db.String(120), nullable=False, default="")
    secondary_name = db.Column(db.String(120), nullable=False, default="")
    secondary_role = db.Column(db.String(120), nullable=False, default="")
    additional_contacts = db.Column(db.Text, nullable=False, default="")

    # Operational ownership/details shown in the middle of each resolver card.
    # Multi-value fields are saved as plain text and parsed by helpers below.
    slack_groups = db.Column(db.Text, nullable=False, default="")
    slack_channels = db.Column(db.Text, nullable=False, default="")
    services = db.Column(db.Text, nullable=False, default="")
    responsibilities = db.Column(db.Text, nullable=False, default="")

    # Resource links live as text because Notes/Runbooks can have several
    # "name | url" entries while Space is just one URL.
    notes_url = db.Column(db.Text, nullable=False, default="")
    runbook_url = db.Column(db.Text, nullable=False, default="")
    conf_url = db.Column(db.Text, nullable=False, default="")

    # Small helper used by Slack/contact fields which are comma seperated.
    # Empty values are removed here so templates dont need to care about them.
    def csv_list(self, value: str) -> list[str]:
        return [item.strip() for item in (value or "").split(",") if item.strip()]

    # Generic URL-per-line parser. Mostly kept around for simple link fields.
    def url_lines(self, value: str) -> list[str]:
        """Return one valid HTTP(S) URL per non-empty line."""
        return [
            item.strip()
            for item in (value or "").splitlines()
            if item.strip().startswith(("https://", "http://"))
        ]

    # Notes / runbooks use "Label | URL" so the table can show a short name
    # instead of a massive link. Bad formated lines are just skipped.
    @property
    def notes_links(self) -> list[dict[str, str]]:
        """Return Notes links as description / URL pairs.

        Expected format:
        Incident Notes | https://example.com/note

        Add one entry per line.
        """
        links: list[dict[str, str]] = []

        for line in (self.notes_url or "").splitlines():
            item = line.strip()
            if not item or "|" not in item:
                continue

            label, url = [part.strip() for part in item.split("|", 1)]

            if not label or not url.startswith(("https://", "http://")):
                continue

            links.append(
                {
                    "label": label,
                    "url": url,
                }
            )

        return links

    @property
    def runbook_links(self) -> list[dict[str, str]]:
        """Return Runbook links as name / URL pairs.

        Expected format:
        TPGI Runbook | https://example.com/runbook

        Add one entry per line.
        """
        links: list[dict[str, str]] = []

        for line in (self.runbook_url or "").splitlines():
            item = line.strip()
            if not item or "|" not in item:
                continue

            label, url = [part.strip() for part in item.split("|", 1)]

            if not label or not url.startswith(("https://", "http://")):
                continue

            links.append({"label": label, "url": url})

        return links

    # Additional contacts are kept comma separated in DB. This changes them
    # into name/role pairs which is much nicer to render in the resolver card.
    @property
    def additional_contact_details(self) -> list[dict[str, str]]:
        """Return additional contacts as name / role pairs.

        Expected format:
        Alexey Mayboroda | Platform Support Analyst

        Multiple contacts can be separated with commas.
        """
        contacts: list[dict[str, str]] = []

        for item in self.csv_list(self.additional_contacts):
            if "|" not in item:
                continue

            name, role = [part.strip() for part in item.split("|", 1)]

            if not name or not role:
                continue

            contacts.append(
                {
                    "name": name,
                    "role": role,
                }
            )

        return contacts

    @property
    def slack_groups_list(self) -> list[str]:
        return self.csv_list(self.slack_groups)

    @property
    def slack_channels_list(self) -> list[str]:
        return self.csv_list(self.slack_channels)

    # Slack channels can be just a name, or "#channel | URL" if we have the link.
    # Older seeded channels have no URL yet so they should still display normally.
    @property
    def slack_channel_links(self) -> list[dict[str, str]]:
        """Return Slack channel labels and optional URLs.

        Preferred editable format:
        #it-sportsbook | https://coolbet.slack.com/archives/C1B9F1ADN

        Seeded source data contains channel names only, so those are displayed
        as non-clickable labels until a URL is added in the edit form.
        """
        channels: list[dict[str, str]] = []

        for item in self.csv_list(self.slack_channels):
            label = item
            url = ""

            if "|" in item:
                label_part, url_part = item.split("|", 1)
                label = label_part.strip()
                url = url_part.strip()
                if not url.startswith(("https://", "http://")):
                    url = ""

            if label:
                channels.append({"label": label, "url": url})

        return channels

    # Services and responsibilities are stored one item per line. Turning them
    # into lists here keeps the Jinja loops very simple.
    @property
    def services_list(self) -> list[str]:
        return [
            item.strip()
            for item in (self.services or "").splitlines()
            if item.strip()
        ]

    @property
    def responsibilities_list(self) -> list[str]:
        return [item.strip() for item in (self.responsibilities or "").splitlines() if item.strip()]


# Tiny key/value table used only for one-time seed/migration markers.
# Its not application settings in the normal user-configurable sense.
class AppSetting(db.Model):
    __tablename__ = "app_settings"

    key = db.Column(db.String(120), primary_key=True)
    value = db.Column(db.String(255), nullable=False, default="")


# These markers stop seed/migration code from running again on every startup.
# Important because manual changes in the DB should not get overwritten later.
V2_SEED_VERSION = "2026-12-02-v2-resolvers-1"
SERVICES_SEED_VERSION = "2026-12-03-v2-services-1"

# Services came from the old resolver documentation. Keeping the map here lets
# older local databases get the new column filled once without a full reseed.
V2_SERVICES = {'DBA': 'PostgreSQL\nPGBouncer\nKafka & Debezium\nPgAdmin\nRedis (Dragonfly)\nRabbitMQ\nMongoDB\nBarman', 'Data Warehouse': 'dotmailer', 'Payments': 'autopayout\npayments2\npayment-packages\npsp-balances\nreconciliation\nwallet\nwallet-proxy\ntax-checker', 'Services': 'aml\nauth\nfeedback\ngeocomply\nhampi-check\nkyc\nliberation\npep\npopulation-registry-checker\npopulation-registry-checker-2\nresponsible-gaming\nsecurity-match\nself-exclusion\nusers\nusers-proxy', 'Casino': 'casino-integrations-* (elk, evolution, hacksaw, hub88, isoftbet, lightnwonder, microgaming, nolimitcity, pragmaticplay, pushgaming, quickspin, relaxgaming, spinomenal, stakelogic, yggdrasil, playgo)\ncasino-game-rounds\ncasino (-tasks)\ncasino-bonuses (-tasks)\ncasino-thrilltech-jackpots\ncasino-integrations-api\ncasino-gate', 'Engineering Platform Team': 'reporting\nfeatures\nintegrity\nalerting\nauth_bo\nip\nasset_management\ncontainers\nkafka-cli\nkafka_connect_debezium_sidecar\nmetrics\nnpm-packages\npusher\nfeeder\ndynamic_pipelines\nsourcebot\nnode_ images'}


# Small DB migration for people who already had resolver_groups.db before
# Services was added. SQLAlchemy create_all() does not add new columns by itself.
def ensure_services_column() -> None:
    """Add the services column to an existing resolver_groups table if needed."""
    # First inspect the real DB schema. create_all() creates missing tables,
    # but it wont alter an already existing table with a new column.
    column_names = {
        column["name"]
        for column in inspect(db.engine).get_columns("resolver_groups")
    }

    if "services" in column_names:
        return

    # Only reaches here on an older DB. The transaction also makes sure the
    # column and its empty default are done together.
    with db.engine.begin() as connection:
        connection.execute(
            text("ALTER TABLE resolver_groups ADD COLUMN services TEXT")
        )
        connection.execute(
            text("UPDATE resolver_groups SET services = '' WHERE services IS NULL")
        )


# Services were added after the original resolver seed, so populate them once
# seperately and then leave whatever somebody edits in the UI alone.
def seed_v2_services() -> None:
    """Populate the Services field once without overwriting later manual edits."""
    # Marker means this migration has already been applied. Without this we
    # would overwrite somebody's manually edited Services on every restart.
    marker = db.session.get(AppSetting, "resolver_services_version")
    if marker and marker.value == SERVICES_SEED_VERSION:
        return

    # Update only resolver names that actually exist in this database.
    for resolver_name, services in V2_SERVICES.items():
        group = ResolverGroup.query.filter_by(name=resolver_name).one_or_none()
        if group is not None:
            group.services = services

    if marker is None:
        marker = AppSetting(
            key="resolver_services_version",
            value=SERVICES_SEED_VERSION,
        )
        db.session.add(marker)
    else:
        marker.value = SERVICES_SEED_VERSION

    db.session.commit()


# Flask app setup. Database tables/migrations happen here first, then routes
# are registered only after the DB is ready to use.
def create_app() -> Flask:
    # Flask object + main configuration. DATABASE_URL can point to MySQL later,
    # otherwise local development just uses the SQLite file in /instance.
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-change-me")
    app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv(
        "DATABASE_URL", "sqlite:///resolver_groups.db"
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    # SQLAlchemy needs the Flask app before any model queries can be used.
    db.init_app(app)

    # Startup DB work needs an app context. Order matters a bit here: create
    # tables first, add newer columns, then apply one-time seed data.
    with app.app_context():
        db.create_all()
        ensure_services_column()
        seed_v2_resolver_groups()
        seed_v2_services()

    # Routes are registered last, once startup/database work is out of the way.
    register_routes(app)
    return app


# Initial V2 resolver list. This only runs once for a fresh/old DB.
# Dont put normal runtime logic in this big block, its basically starting data.
def seed_v2_resolver_groups() -> None:
    """Load the supplied V2 resolver list once, replacing demo/old resolver rows."""
    # Same idea as the Services marker: dont rebuild resolver data once this
    # exact seed has already been applied.
    marker = db.session.get(AppSetting, "resolver_seed_version")
    if marker and marker.value == V2_SEED_VERSION:
        return

    # This first seed intentionally replaces the old demo/V1 rows. It only
    # happens once, before the marker below is written.
    ResolverGroup.query.delete()

    # Source resolver data. Its long, but keeping each resolver explicit makes
    # it much easier to compare with the old Jira/Confluence page if needed.
    seed_rows = [
        ResolverGroup(
            name='Sportsbook',
            version="V2",
            team='Sportsbook',
            description='Software issues, FO bugs/errors, feature support',
            primary_name='Mikk Sillaste',
            primary_role='Senior Product Manager, Sportsbook',
            secondary_name='Henri Mikkola',
            secondary_role='Head of B2B Sportsbook',
            additional_contacts='Ivan Makarov (Deactivated) | Vice President, Development, Anil Özdemir | Software Engineer, Youssef Nour Bouhlel | Software Engineer, Diana Morozova (Deactivated) | QA Engineer, Nadir Ben Said | Lead, Senior Software Engineer',
            slack_groups='@sportsbook-it-team, @sportsbook-core, @sportsbook-it-duty, @sportsbook-50kent, @sportsbook-celsius',
            slack_channels='#it-sportsbook, #ext-station-sportsbook-support, #wynnbet-sportsbook-support, #ivc-sportsbook-support, #sportsbook-dba, #sportsbook-bi-team',
            responsibilities='Software issues, FO bugs/errors, feature support\nSB operational questions (ticket resulting, odds, bet placement)\nBO permissions, UI, Ratings Config',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='Retail',
            version="V2",
            team='Retail',
            description='Retail support: kiosks, OTC, digital boards, printed tickets, BO reporting discrepancies',
            primary_name='Aleksei Timošenko',
            primary_role='Director, Retail & SIM Product',
            secondary_name='Kevin Tenney',
            secondary_role='Senior Director, Retail Operations',
            additional_contacts='Anri Niinemägi | QA Engineer, Anton Kukin | Software Engineer',
            slack_groups='@retail-it-devs, @it-retail-qa',
            slack_channels='#it-retail-team, #qa-retail-team',
            responsibilities='Retail support: kiosks, OTC, digital boards, printed tickets, BO reporting discrepancies\nKiosk down / not responding / won’t accept bills\nSB operational questions via #it-retail-team',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='New Request Retail',
            version="V2",
            team='Retail',
            description='Handle new requests related to Retail',
            primary_name='Kevin Tenney',
            primary_role='Senior Director, Retail Operations',
            secondary_name='',
            secondary_role='',
            additional_contacts='',
            slack_groups='',
            slack_channels='',
            responsibilities='Handle new requests related to Retail',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='New Request General',
            version="V2",
            team='General',
            description='Handle all other general requests',
            primary_name='Blake Riley',
            primary_role='Director, B2B Sports Project Management',
            secondary_name='',
            secondary_role='',
            additional_contacts='',
            slack_groups='',
            slack_channels='',
            responsibilities='Handle all other general requests',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='InfoSec',
            version="V2",
            team='InfoSec',
            description='Security requests: firewall updates, IP whitelisting, WAF rules',
            primary_name='Isuru Samaradiwakara',
            primary_role='Security Operations Lead',
            secondary_name='Aleksandr Semenov',
            secondary_role='Lead Security Engineer',
            additional_contacts='Ayooluwa Samuel Ayoola | Security Engineer',
            slack_groups='@infosec',
            slack_channels='#infosec-lobby',
            responsibilities='Security requests: firewall updates, IP whitelisting, WAF rules\nInfoSec incidents: data breach, attack, policy violation\nV2 BO Access Control\nKeycloak Cluster/Namespace Implementation\nVault Implementation\nPrisma Configuration & Management\nImperva WAF, DDoS, ABP Configuration & Management\nSecurity Task Automation',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='Infrastructure',
            version="V2",
            team='Infrastructure',
            description='OPS-related issues, often signaled via Slack',
            primary_name='Aleksei Chuikov',
            primary_role='Infrastructure Team and Project Manager, IT Operations',
            secondary_name='Kristjan Võrk',
            secondary_role='Senior Director, IT Operations',
            additional_contacts='Eranga Pamode Wickramasinghe | Infrastructure Engineer, Mykhailo Kravchuk | Senior Infrastructure Engineer',
            slack_groups='@infra-it-team',
            slack_channels='#it-ops-lobby',
            responsibilities='OPS-related issues, often signaled via Slack\nPerformance issues & general connectivity troubleshooting\nCommunication with 3rd parties (server providers)',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='Dev Ops',
            version="V2",
            team='DevOps',
            description='CI/CD pipeline design, implementation, and maintenance',
            primary_name='Jaanus Rauk',
            primary_role='DevOps Lead',
            secondary_name='Kristjan Võrk',
            secondary_role='Senior Director, IT Operations',
            additional_contacts='Marsel Akhmyednov | Senior DevOps Engineer',
            slack_groups='@devops-it-team',
            slack_channels='#it-ops-lobby',
            responsibilities='CI/CD pipeline design, implementation, and maintenance\nApplication deployment automation and orchestration\nInfrastructure as Code (IaC) for application environments\nPostgres (DB, Barman, Pgbouncer)\nMessage Brokers (Kafka, RabbitMQ)\nLogging, Monitoring, Alerting (Kibana, Prometheus, Karma)\nAccess, Password management (Keycloak, Vaults)\nS3 Storage (Minio)\nIngress (Imperva, Nginx, DNS)\nGitOps provisioning (Terraform, Jenkins etc)\nBI support (Tableau, Plan A etc)',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='DBA',
            version="V2",
            team='DBA',
            description='Database installation, configuration, and performance tuning',
            primary_name='Umut Pazarbasi',
            primary_role='Team Lead, Database Administration',
            secondary_name='Kristjan Võrk',
            secondary_role='Senior Director, IT Operations',
            additional_contacts='Benyamin Teymoori | Database Administrator',
            slack_groups='@dba-it-team',
            slack_channels='#it-dba-lobby',
            responsibilities='Database installation, configuration, and performance tuning\nDatabase security, backup, and recovery procedures\nDatabase monitoring and capacity planning\nData migration and replication management\nQuery optimization and schema management',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='Data Warehouse',
            version="V2",
            team='Data Warehouse',
            description='DWH issues & investigations',
            primary_name='Maksim Radtšenko',
            primary_role='Data Engineer',
            secondary_name='Abdelrahman Elnahas',
            secondary_role='Data Warehouse Developer',
            additional_contacts='Ayushmat Soni | Reporting Engineer, Adrian Fernando Merino (Deactivated) | Reporting Engineer',
            slack_groups='@data-warehouse-it-team',
            slack_channels='#it-warehouse-team',
            responsibilities='DWH issues & investigations\nReporting requests (Wynn MA EBH, IVC MS, STN Audit etc)\nSB operational questions: Slack #ivc-it-support',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='Reporting',
            version="V2",
            team='Reporting',
            description='Report issues, ad-hoc reports, regulatory reporting',
            primary_name='Kristjan Haavel',
            primary_role='Product Owner',
            secondary_name='',
            secondary_role='',
            additional_contacts='Ayushmat Soni | Reporting Engineer, Adrian Fernando Merino (Deactivated) | Reporting Engineer, Konstantin Skorohodov | Reporting Engineer, Maddi Anderson | Requested participant for Station-related issues, Matthew Riddle | Principle Developer',
            slack_groups='@it-reporting-team',
            slack_channels='#it-reporting-dwh',
            responsibilities='Report issues, ad-hoc reports, regulatory reporting\nSB operational questions (ticket resulting, odds, bet placement issues, etc)\nResponsible for Wynn MA, EBH and IVC MS reports',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='Payments',
            version="V2",
            team='Payments',
            description='Handle withdrawals, deposits, wallet operations',
            primary_name='Maryna Havryliuk',
            primary_role='Director of Product Development',
            secondary_name='Mari Lepik',
            secondary_role='Senior Product Manager, Services',
            additional_contacts='Silver Pedak | Software Engineer, Thamali Sugathadasa (Deactivated) | QA Engineer',
            slack_groups='@teampsp, @payments-it-team',
            slack_channels='#it-payments-team',
            responsibilities='Handle withdrawals, deposits, wallet operations',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='Services',
            version="V2",
            team='Services',
            description='End-user support: login & registration, migration, KYC, chat provider, responsible gaming',
            primary_name='Mari Lepik',
            primary_role='Senior Product Manager, Services',
            secondary_name='Henry Viirmäe',
            secondary_role='Software Engineer',
            additional_contacts='Thamali Sugathadasa (Deactivated) | QA Engineer, Vyacheslav Markov | System Administrator / Ops representative',
            slack_groups='@services-it-team',
            slack_channels='#talk-to-services',
            responsibilities='End-user support: login & registration, migration, KYC, chat provider, responsible gaming',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='Marketing',
            version="V2",
            team='Marketing',
            description='Troubleshooting campaign creation, promotion functionality and daily mission issues',
            primary_name='Vitali Gujevski',
            primary_role='Software Development Team Lead',
            secondary_name='',
            secondary_role='',
            additional_contacts='Henry Viirmäe | Software Engineer, Pooja Yadav | Data Engineer',
            slack_groups='@marketing-it-team, @marketing-crm-team',
            slack_channels='#it-marketing, #marketing-dba',
            responsibilities='Troubleshooting campaign creation, promotion functionality and daily mission issues\nThunderbite Wheels\nChecking potential marketing campaign issues',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='Mobile Apps',
            version="V2",
            team='Mobile Apps',
            description='Mobile app support',
            primary_name='Richard Ellison',
            primary_role='Lead, Business Analyst',
            secondary_name='',
            secondary_role='',
            additional_contacts='Liliya Mihaylova | Android Developer, Pavel Kovachev | Android Developer',
            slack_groups='sim_app_dev',
            slack_channels='#it-mobile-app',
            responsibilities='Mobile app support\nGeolocation errors',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='Casino',
            version="V2",
            team='Casino',
            description='Casino Platform',
            primary_name='Yury Pronin',
            primary_role='Director, Development',
            secondary_name='Ivan Makarov (Deactivated)',
            secondary_role='Vice President, Development',
            additional_contacts='Kaur Rikkinen | Software Developer, Casino Platform, Usama Tariq (Deactivated) | QA Engineer',
            slack_groups='@it-casino-platform-team, @it-casino-features-team',
            slack_channels='#it-casino-platform, #casino-dba',
            responsibilities='Casino Platform\nCasino Features',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='Casino Operations Team',
            version="V2",
            team='Casino',
            description='Investigate game loading issues, integration-related questions, and hidden/unavailable games',
            primary_name='Nikolay Davidov',
            primary_role='Content Executive',
            secondary_name='Lyuboslav Vakov',
            secondary_role='Content Executive',
            additional_contacts='',
            slack_groups='@it-casino-platform-team, @it-casino-features-team',
            slack_channels='#it-casino-platform, #casino-dba',
            responsibilities='Investigate game loading issues, integration-related questions, and hidden/unavailable games',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='Engineering Platform Team',
            version="V2",
            team='Engineering Platform',
            description='Support all engineering teams by providing stable shared infrastructure and operational tooling',
            primary_name='Kristian Liibert (Deactivated)',
            primary_role='Software Developer',
            secondary_name='Mihkel Kuusküll',
            secondary_role='Software Developer',
            additional_contacts='Kristjan Tammekivi | Software Developer',
            slack_groups='@platform-it-team',
            slack_channels='#it-platform-team',
            responsibilities='Support all engineering teams by providing stable shared infrastructure and operational tooling',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='Frontend',
            version="V2",
            team='Frontend',
            description='Coolbet-frontend',
            primary_name='Sergiy Tymoshenko',
            primary_role='Front-End Team Lead',
            secondary_name='Artjom Šakirov',
            secondary_role='Software Development Team Lead',
            additional_contacts='Andrei Samborskii | Software Engineer',
            slack_groups='@front-end-team',
            slack_channels='#it-frontend',
            responsibilities='Coolbet-frontend\nDigital-board-ui\nB2b-backoffice (shared)',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='SIM CRM',
            version="V2",
            team='SIM CRM',
            description='Promotion of SIM games and CRM for land based casino partners',
            primary_name='Ryan Parr',
            primary_role='SIM CRM Manager',
            secondary_name='',
            secondary_role='',
            additional_contacts='Sanja Jovcheska | CRM executive, Erika Knos | CRM executive',
            slack_groups='',
            slack_channels='#it-marketing, #sim-v2',
            responsibilities='Promotion of SIM games and CRM for land based casino partners',
            notes_url="",
            runbook_url="",
            conf_url="",
        ),
        ResolverGroup(
            name='BI Team',
            version="V2",
            team='BI',
            description='Managing Tableau dashboards, campaign reporting, KPI tracking and dashboard upkeep including Marketing metrics',
            primary_name='Murat Can Simsek',
            primary_role='Senior Manager, Business Intelligence',
            secondary_name='',
            secondary_role='',
            additional_contacts='Stiina Kõiv | Data Governance Lead',
            slack_groups='',
            slack_channels='#talk-to-bi-team',
            responsibilities='Managing Tableau dashboards, campaign reporting, KPI tracking and dashboard upkeep including Marketing metrics',
            notes_url="",
            runbook_url="",
            conf_url="",
        )
    ]

    # Add everything in one go, then save the seed marker in the same commit.
    db.session.add_all(seed_rows)

    if marker is None:
        marker = AppSetting(key="resolver_seed_version", value=V2_SEED_VERSION)
        db.session.add(marker)
    else:
        marker.value = V2_SEED_VERSION

    db.session.commit()


# Keep version values predictable even if something strange is submitted.
def normalise_version(value: str) -> str:
    version = (value or "V2").strip().upper()
    return version if version in {"V1", "V2"} else "V2"


# One place for mapping modal fields to the DB model. Both create and edit use
# this so the two forms dont slowly become different from each other.
def apply_form(group: ResolverGroup) -> None:
    # General resolver details. strip() prevents accidental spaces becoming
    # part of a name/team and making search results look odd.
    group.name = request.form.get("name", "").strip()
    group.version = normalise_version(request.form.get("version", "V2"))
    group.team = request.form.get("team", "General").strip() or "General"
    group.description = request.form.get("description", "").strip()
    # Assignees and extra contacts.
    group.primary_name = request.form.get("primary_name", "").strip()
    group.primary_role = request.form.get("primary_role", "").strip()
    group.secondary_name = request.form.get("secondary_name", "").strip()
    group.secondary_role = request.form.get("secondary_role", "").strip()
    group.additional_contacts = request.form.get("additional_contacts", "").strip()
    # Routing information / ownership details.
    group.slack_groups = request.form.get("slack_groups", "").strip()
    group.slack_channels = request.form.get("slack_channels", "").strip()
    group.services = request.form.get("services", "").strip()
    group.responsibilities = request.form.get("responsibilities", "").strip()
    # Resource links at the end of the card.
    group.notes_url = request.form.get("notes_url", "").strip()
    group.runbook_url = request.form.get("runbook_url", "").strip()
    group.conf_url = request.form.get("conf_url", "").strip()


# All web endpoints are kept together here. Nothing too complex: list/search,
# create, update, delete and a tiny health check.
def register_routes(app: Flask) -> None:
    @app.get("/")
    def index():
        # Read optional query-string filters. Currently the top UI mostly uses q,
        # but version/team support is left here for direct links or later UI use.
        q = request.args.get("q", "").strip()
        version = request.args.get("version", "").strip().upper()
        team = request.args.get("team", "").strip()

        # Global search checks most of the useful text fields, including Services.
        # ilike keeps it case-insensitive which is nicer for quick support searches.
        query = ResolverGroup.query
        if q:
            like = f"%{q}%"
            query = query.filter(
                or_(
                    ResolverGroup.name.ilike(like),
                    ResolverGroup.description.ilike(like),
                    ResolverGroup.primary_name.ilike(like),
                    ResolverGroup.secondary_name.ilike(like),
                    ResolverGroup.additional_contacts.ilike(like),
                    ResolverGroup.slack_groups.ilike(like),
                    ResolverGroup.slack_channels.ilike(like),
                    ResolverGroup.services.ilike(like),
                    ResolverGroup.responsibilities.ilike(like),
                )
            )
        if version in {"V1", "V2"}:
            query = query.filter_by(version=version)
        if team:
            query = query.filter_by(team=team)

        # Final rows shown on screen are always alphabetic. all_groups is kept
        # seperate because the Total stat should not shrink when searching.
        groups = query.order_by(ResolverGroup.name.asc()).all()
        all_groups = ResolverGroup.query.all()
        teams = sorted({g.team for g in all_groups if g.team})

        stats = {
            "total": len(all_groups),
        }

        # Everything Jinja needs for the main page is passed in one place.
        return render_template(
            "index.html",
            groups=groups,
            teams=teams,
            stats=stats,
            filters={"q": q, "version": version, "team": team},
        )

    # Create has a few required fields because a resolver with no owner or
    # responsibilities isnt very useful in an incident.
    @app.post("/resolver-groups")
    def create_group():
        group = ResolverGroup()
        apply_form(group)

        # New resolver groups are always V2.
        group.version = "V2"

        required_fields = {
            "Name": group.name,
            "Team": group.team,
            "Primary assignee": group.primary_name,
            "Primary role": group.primary_role,
            "Responsibilities": group.responsibilities,
        }
        # Server-side validation is still needed even though HTML has required,
        # since browser validation can be bypassed.
        missing = [label for label, value in required_fields.items() if not value]
        if missing:
            flash(f"Required fields missing: {', '.join(missing)}.", "error")
            return redirect(url_for("index"))

        # Commit may fail for example when a resolver name already exists.
        # Rollback keeps the SQLAlchemy session usable after that error.
        db.session.add(group)
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            flash("Could not create the resolver group. The name may already exist.", "error")
            return redirect(url_for("index"))

        flash(f"{group.name} was created.", "success")
        return redirect(url_for("index"))

    # Edit uses the same apply_form() mapping as create. Existing IDs stay the
    # same so links/modals dont jump around after an update.
    @app.post("/resolver-groups/<int:group_id>/update")
    def update_group(group_id: int):
        group = db.get_or_404(ResolverGroup, group_id)
        apply_form(group)

        # This dashboard contains V2 resolver groups only.
        group.version = "V2"
        if not group.name:
            flash("Resolver group name is required.", "error")
            return redirect(url_for("index"))

        # Same transaction protection as create, mainly catches duplicate names.
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            flash("Could not update the resolver group. The name may already exist.", "error")
            return redirect(url_for("index"))

        flash(f"{group.name} was updated.", "success")
        return redirect(url_for("index"))

    # Delete is a POST so simply opening a URL can never remove a resolver.
    # Browser-side JS asks for confirmation before this route is submitted.
    @app.post("/resolver-groups/<int:group_id>/delete")
    def delete_group(group_id: int):
        group = db.get_or_404(ResolverGroup, group_id)
        name = group.name
        db.session.delete(group)
        db.session.commit()
        flash(f"{name} was deleted.", "success")
        return redirect(url_for("index"))

    # Very small endpoint for a future uptime/health monitor. No DB query on
    # purpose, its mainly checking that Flask itself is responding.
    @app.get("/health")
    def health():
        return {"status": "ok"}


# Create the application when this module is imported by Flask/tests as well.
app = create_app()


# Direct local run: `python app.py`. FLASK_DEBUG=0 turns the auto-reloader off.
if __name__ == "__main__":
    app.run(debug=os.getenv("FLASK_DEBUG", "1") == "1")
