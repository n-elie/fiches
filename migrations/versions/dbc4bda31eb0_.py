"""peak_formulas.annotation_id ON DELETE CASCADE

Revision ID: dbc4bda31eb0
Revises: bc3763cc1fb7
Create Date: 2026-12-08 23:33:49.658867

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'dbc4bda31eb0'
down_revision = 'bc3763cc1fb7'
branch_labels = None
depends_on = None


def _fk_name():
    """Nom de la FK annotation_id -> peak_annotations (None sur SQLite, ex. 'peak_formulas_ibfk_1' sur MySQL)."""
    insp = sa.inspect(op.get_bind())
    for fk in insp.get_foreign_keys('peak_formulas'):
        if fk.get('referred_table') == 'peak_annotations' \
                and 'annotation_id' in (fk.get('constrained_columns') or []):
            return fk.get('name')
    return None


def upgrade():
    fk_name = _fk_name()
    with op.batch_alter_table('peak_formulas', schema=None) as batch_op:
        if fk_name:
            # MySQL : la FK a un nom -> on la supprime explicitement
            batch_op.drop_constraint(fk_name, type_='foreignkey')
        # SQLite : nom None -> batch_alter_table recrée la table, l'ancienne FK disparaît d'elle-même
        batch_op.create_foreign_key('fk_peak_formulas_annotation', 'peak_annotations',
                                     ['annotation_id'], ['id'], ondelete='CASCADE')


def downgrade():
    fk_name = _fk_name()
    with op.batch_alter_table('peak_formulas', schema=None) as batch_op:
        if fk_name == 'fk_peak_formulas_annotation' or fk_name is None:
            batch_op.drop_constraint('fk_peak_formulas_annotation', type_='foreignkey')
        elif fk_name:
            batch_op.drop_constraint(fk_name, type_='foreignkey')
        batch_op.create_foreign_key('fk_peak_formulas_annotation', 'peak_annotations',
                                     ['annotation_id'], ['id'])