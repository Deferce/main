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
        Demo Runbook | https://example.com/runbook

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
        Demo Analyst 01 | Support Analyst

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
        #demo-alpha | https://example.slack.com/archives/DEMO01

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
V2_SEED_VERSION = "2026-12-08-public-demo-resolvers-1"
SERVICES_SEED_VERSION = "2026-12-08-public-demo-services-1"

# Demo Services map. All values below are synthetic.
V2_SERVICES = {'Alpha Operations': 'alpha-api\nalpha-worker\nalpha-monitor', 'Beacon Support': 'beacon-api\nbeacon-worker\nbeacon-monitor', 'Cedar Platform': 'cedar-api\ncedar-worker\ncedar-monitor', 'Delta Security': 'delta-api\ndelta-worker\ndelta-monitor', 'Echo Infrastructure': 'echo-api\necho-worker\necho-monitor', 'Falcon Automation': 'falcon-api\nfalcon-worker\nfalcon-monitor', 'Galaxy Database': 'galaxy-api\ngalaxy-worker\ngalaxy-monitor', 'Harbor Data': 'harbor-api\nharbor-worker\nharbor-monitor', 'Indigo Reporting': 'indigo-api\nindigo-worker\nindigo-monitor', 'Jupiter Payments': 'jupiter-api\njupiter-worker\njupiter-monitor', 'Keystone Services': 'keystone-api\nkeystone-worker\nkeystone-monitor', 'Lunar Marketing': 'lunar-api\nlunar-worker\nlunar-monitor', 'Metro Mobile': 'metro-api\nmetro-worker\nmetro-monitor', 'Nova Applications': 'nova-api\nnova-worker\nnova-monitor', 'Orion Content': 'orion-api\norion-worker\norion-monitor', 'Pulse Integrations': 'pulse-api\npulse-worker\npulse-monitor', 'Quartz Engineering': 'quartz-api\nquartz-worker\nquartz-monitor', 'River Frontend': 'river-api\nriver-worker\nriver-monitor', 'Summit CRM': 'summit-api\nsummit-worker\nsummit-monitor', 'Vertex Analytics': 'vertex-api\nvertex-worker\nvertex-monitor'}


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


# Public demo resolver list. This replaces any older seeded dataset once.
# Dont put normal runtime logic in this big block, its basically starting data.
def seed_v2_resolver_groups() -> None:
    """Load synthetic resolver data once for the public demo build."""
    # Same idea as the Services marker: dont rebuild resolver data once this
    # exact seed has already been applied.
    marker = db.session.get(AppSetting, "resolver_seed_version")
    if marker and marker.value == V2_SEED_VERSION:
        return

    # This first seed intentionally replaces the old demo/V1 rows. It only
    # happens once, before the marker below is written.
    ResolverGroup.query.delete()

    # Synthetic demo data. None of these teams, people, channels or services are real.
    seed_rows = [
        ResolverGroup(
            name='Alpha Operations',
            version="V2",
            team='Operations',
            description='Demo resolver group for operations support and escalation',
            primary_name='Demo Lead 01',
            primary_role='Operations Lead',
            secondary_name='Demo Engineer 01',
            secondary_role='Senior Operations Engineer',
            additional_contacts='Demo Analyst 01 | Support Analyst, Demo Specialist 01 | Technical Specialist',
            slack_groups='@demo-alpha-operations',
            slack_channels='#demo-alpha | https://example.slack.com/archives/DEMO01',
            services='alpha-api\nalpha-worker\nalpha-monitor',
            responsibilities='Handle demo operations incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Beacon Support',
            version="V2",
            team='Support',
            description='Demo resolver group for support support and escalation',
            primary_name='Demo Lead 02',
            primary_role='Support Lead',
            secondary_name='Demo Engineer 02',
            secondary_role='Senior Support Engineer',
            additional_contacts='Demo Analyst 02 | Support Analyst, Demo Specialist 02 | Technical Specialist',
            slack_groups='@demo-beacon-support',
            slack_channels='#demo-beacon | https://example.slack.com/archives/DEMO02',
            services='beacon-api\nbeacon-worker\nbeacon-monitor',
            responsibilities='Handle demo support incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Cedar Platform',
            version="V2",
            team='Platform',
            description='Demo resolver group for platform support and escalation',
            primary_name='Demo Lead 03',
            primary_role='Platform Lead',
            secondary_name='Demo Engineer 03',
            secondary_role='Senior Platform Engineer',
            additional_contacts='Demo Analyst 03 | Support Analyst, Demo Specialist 03 | Technical Specialist',
            slack_groups='@demo-cedar-platform',
            slack_channels='#demo-cedar | https://example.slack.com/archives/DEMO03',
            services='cedar-api\ncedar-worker\ncedar-monitor',
            responsibilities='Handle demo platform incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Delta Security',
            version="V2",
            team='Security',
            description='Demo resolver group for security support and escalation',
            primary_name='Demo Lead 04',
            primary_role='Security Lead',
            secondary_name='Demo Engineer 04',
            secondary_role='Senior Security Engineer',
            additional_contacts='Demo Analyst 04 | Support Analyst, Demo Specialist 04 | Technical Specialist',
            slack_groups='@demo-delta-security',
            slack_channels='#demo-delta | https://example.slack.com/archives/DEMO04',
            services='delta-api\ndelta-worker\ndelta-monitor',
            responsibilities='Handle demo security incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Echo Infrastructure',
            version="V2",
            team='Infrastructure',
            description='Demo resolver group for infrastructure support and escalation',
            primary_name='Demo Lead 05',
            primary_role='Infrastructure Lead',
            secondary_name='Demo Engineer 05',
            secondary_role='Senior Infrastructure Engineer',
            additional_contacts='Demo Analyst 05 | Support Analyst, Demo Specialist 05 | Technical Specialist',
            slack_groups='@demo-echo-infrastructure',
            slack_channels='#demo-echo | https://example.slack.com/archives/DEMO05',
            services='echo-api\necho-worker\necho-monitor',
            responsibilities='Handle demo infrastructure incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Falcon Automation',
            version="V2",
            team='DevOps',
            description='Demo resolver group for devops support and escalation',
            primary_name='Demo Lead 06',
            primary_role='DevOps Lead',
            secondary_name='Demo Engineer 06',
            secondary_role='Senior DevOps Engineer',
            additional_contacts='Demo Analyst 06 | Support Analyst, Demo Specialist 06 | Technical Specialist',
            slack_groups='@demo-falcon-automation',
            slack_channels='#demo-falcon | https://example.slack.com/archives/DEMO06',
            services='falcon-api\nfalcon-worker\nfalcon-monitor',
            responsibilities='Handle demo devops incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Galaxy Database',
            version="V2",
            team='Database',
            description='Demo resolver group for database support and escalation',
            primary_name='Demo Lead 07',
            primary_role='Database Lead',
            secondary_name='Demo Engineer 07',
            secondary_role='Senior Database Engineer',
            additional_contacts='Demo Analyst 07 | Support Analyst, Demo Specialist 07 | Technical Specialist',
            slack_groups='@demo-galaxy-database',
            slack_channels='#demo-galaxy | https://example.slack.com/archives/DEMO07',
            services='galaxy-api\ngalaxy-worker\ngalaxy-monitor',
            responsibilities='Handle demo database incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Harbor Data',
            version="V2",
            team='Data',
            description='Demo resolver group for data support and escalation',
            primary_name='Demo Lead 08',
            primary_role='Data Lead',
            secondary_name='Demo Engineer 08',
            secondary_role='Senior Data Engineer',
            additional_contacts='Demo Analyst 08 | Support Analyst, Demo Specialist 08 | Technical Specialist',
            slack_groups='@demo-harbor-data',
            slack_channels='#demo-harbor | https://example.slack.com/archives/DEMO08',
            services='harbor-api\nharbor-worker\nharbor-monitor',
            responsibilities='Handle demo data incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Indigo Reporting',
            version="V2",
            team='Reporting',
            description='Demo resolver group for reporting support and escalation',
            primary_name='Demo Lead 09',
            primary_role='Reporting Lead',
            secondary_name='Demo Engineer 09',
            secondary_role='Senior Reporting Engineer',
            additional_contacts='Demo Analyst 09 | Support Analyst, Demo Specialist 09 | Technical Specialist',
            slack_groups='@demo-indigo-reporting',
            slack_channels='#demo-indigo | https://example.slack.com/archives/DEMO09',
            services='indigo-api\nindigo-worker\nindigo-monitor',
            responsibilities='Handle demo reporting incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Jupiter Payments',
            version="V2",
            team='Payments',
            description='Demo resolver group for payments support and escalation',
            primary_name='Demo Lead 10',
            primary_role='Payments Lead',
            secondary_name='Demo Engineer 10',
            secondary_role='Senior Payments Engineer',
            additional_contacts='Demo Analyst 10 | Support Analyst, Demo Specialist 10 | Technical Specialist',
            slack_groups='@demo-jupiter-payments',
            slack_channels='#demo-jupiter | https://example.slack.com/archives/DEMO10',
            services='jupiter-api\njupiter-worker\njupiter-monitor',
            responsibilities='Handle demo payments incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Keystone Services',
            version="V2",
            team='Services',
            description='Demo resolver group for services support and escalation',
            primary_name='Demo Lead 11',
            primary_role='Services Lead',
            secondary_name='Demo Engineer 11',
            secondary_role='Senior Services Engineer',
            additional_contacts='Demo Analyst 11 | Support Analyst, Demo Specialist 11 | Technical Specialist',
            slack_groups='@demo-keystone-services',
            slack_channels='#demo-keystone | https://example.slack.com/archives/DEMO11',
            services='keystone-api\nkeystone-worker\nkeystone-monitor',
            responsibilities='Handle demo services incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Lunar Marketing',
            version="V2",
            team='Marketing',
            description='Demo resolver group for marketing support and escalation',
            primary_name='Demo Lead 12',
            primary_role='Marketing Lead',
            secondary_name='Demo Engineer 12',
            secondary_role='Senior Marketing Engineer',
            additional_contacts='Demo Analyst 12 | Support Analyst, Demo Specialist 12 | Technical Specialist',
            slack_groups='@demo-lunar-marketing',
            slack_channels='#demo-lunar | https://example.slack.com/archives/DEMO12',
            services='lunar-api\nlunar-worker\nlunar-monitor',
            responsibilities='Handle demo marketing incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Metro Mobile',
            version="V2",
            team='Mobile',
            description='Demo resolver group for mobile support and escalation',
            primary_name='Demo Lead 13',
            primary_role='Mobile Lead',
            secondary_name='Demo Engineer 13',
            secondary_role='Senior Mobile Engineer',
            additional_contacts='Demo Analyst 13 | Support Analyst, Demo Specialist 13 | Technical Specialist',
            slack_groups='@demo-metro-mobile',
            slack_channels='#demo-metro | https://example.slack.com/archives/DEMO13',
            services='metro-api\nmetro-worker\nmetro-monitor',
            responsibilities='Handle demo mobile incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Nova Applications',
            version="V2",
            team='Applications',
            description='Demo resolver group for applications support and escalation',
            primary_name='Demo Lead 14',
            primary_role='Applications Lead',
            secondary_name='Demo Engineer 14',
            secondary_role='Senior Applications Engineer',
            additional_contacts='Demo Analyst 14 | Support Analyst, Demo Specialist 14 | Technical Specialist',
            slack_groups='@demo-nova-applications',
            slack_channels='#demo-nova | https://example.slack.com/archives/DEMO14',
            services='nova-api\nnova-worker\nnova-monitor',
            responsibilities='Handle demo applications incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Orion Content',
            version="V2",
            team='Content',
            description='Demo resolver group for content support and escalation',
            primary_name='Demo Lead 15',
            primary_role='Content Lead',
            secondary_name='Demo Engineer 15',
            secondary_role='Senior Content Engineer',
            additional_contacts='Demo Analyst 15 | Support Analyst, Demo Specialist 15 | Technical Specialist',
            slack_groups='@demo-orion-content',
            slack_channels='#demo-orion | https://example.slack.com/archives/DEMO15',
            services='orion-api\norion-worker\norion-monitor',
            responsibilities='Handle demo content incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Pulse Integrations',
            version="V2",
            team='Integrations',
            description='Demo resolver group for integrations support and escalation',
            primary_name='Demo Lead 16',
            primary_role='Integrations Lead',
            secondary_name='Demo Engineer 16',
            secondary_role='Senior Integrations Engineer',
            additional_contacts='Demo Analyst 16 | Support Analyst, Demo Specialist 16 | Technical Specialist',
            slack_groups='@demo-pulse-integrations',
            slack_channels='#demo-pulse | https://example.slack.com/archives/DEMO16',
            services='pulse-api\npulse-worker\npulse-monitor',
            responsibilities='Handle demo integrations incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Quartz Engineering',
            version="V2",
            team='Engineering',
            description='Demo resolver group for engineering support and escalation',
            primary_name='Demo Lead 17',
            primary_role='Engineering Lead',
            secondary_name='Demo Engineer 17',
            secondary_role='Senior Engineering Engineer',
            additional_contacts='Demo Analyst 17 | Support Analyst, Demo Specialist 17 | Technical Specialist',
            slack_groups='@demo-quartz-engineering',
            slack_channels='#demo-quartz | https://example.slack.com/archives/DEMO17',
            services='quartz-api\nquartz-worker\nquartz-monitor',
            responsibilities='Handle demo engineering incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='River Frontend',
            version="V2",
            team='Frontend',
            description='Demo resolver group for frontend support and escalation',
            primary_name='Demo Lead 18',
            primary_role='Frontend Lead',
            secondary_name='Demo Engineer 18',
            secondary_role='Senior Frontend Engineer',
            additional_contacts='Demo Analyst 18 | Support Analyst, Demo Specialist 18 | Technical Specialist',
            slack_groups='@demo-river-frontend',
            slack_channels='#demo-river | https://example.slack.com/archives/DEMO18',
            services='river-api\nriver-worker\nriver-monitor',
            responsibilities='Handle demo frontend incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Summit CRM',
            version="V2",
            team='CRM',
            description='Demo resolver group for crm support and escalation',
            primary_name='Demo Lead 19',
            primary_role='CRM Lead',
            secondary_name='Demo Engineer 19',
            secondary_role='Senior CRM Engineer',
            additional_contacts='Demo Analyst 19 | Support Analyst, Demo Specialist 19 | Technical Specialist',
            slack_groups='@demo-summit-crm',
            slack_channels='#demo-summit | https://example.slack.com/archives/DEMO19',
            services='summit-api\nsummit-worker\nsummit-monitor',
            responsibilities='Handle demo crm incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
        ),
        ResolverGroup(
            name='Vertex Analytics',
            version="V2",
            team='Analytics',
            description='Demo resolver group for analytics support and escalation',
            primary_name='Demo Lead 20',
            primary_role='Analytics Lead',
            secondary_name='Demo Engineer 20',
            secondary_role='Senior Analytics Engineer',
            additional_contacts='Demo Analyst 20 | Support Analyst, Demo Specialist 20 | Technical Specialist',
            slack_groups='@demo-vertex-analytics',
            slack_channels='#demo-vertex | https://example.slack.com/archives/DEMO20',
            services='vertex-api\nvertex-worker\nvertex-monitor',
            responsibilities='Handle demo analytics incidents\nInvestigate technical issues\nCoordinate escalations and follow-up',
            notes_url="Demo Notes | https://example.com/notes",
            runbook_url="Demo Runbook | https://example.com/runbook",
            conf_url="https://example.com/space",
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
