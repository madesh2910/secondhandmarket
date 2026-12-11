from sqlalchemy import inspect, text
from sqlalchemy.schema import CreateColumn

from extensions import db
from models import Order, Product, User


LEGACY_COLUMNS = {
    User: ("last_seen", "is_active"),
    Product: ("attributes", "view_count", "is_hidden"),
    Order: ("order_status", "payment_status", "tracking_number", "payment_id"),
}


def upgrade_schema():
    inspector = inspect(db.engine)

    for model, column_names in LEGACY_COLUMNS.items():
        table_name = model.__tablename__
        if not inspector.has_table(table_name):
            continue

        existing = {column["name"] for column in inspector.get_columns(table_name)}
        table_sql = db.engine.dialect.identifier_preparer.quote(table_name)

        for column_name in column_names:
            if column_name in existing:
                continue

            column = model.__table__.c[column_name]
            column_sql = str(CreateColumn(column).compile(dialect=db.engine.dialect))
            db.session.execute(text(
                f"ALTER TABLE {table_sql} ADD COLUMN {column_sql}"
            ))
            db.session.commit()
            existing.add(column_name)
            print(f"Added {table_name}.{column_name}")

    db.create_all()
    db.session.commit()


if __name__ == "__main__":
    from app import create_app

    app = create_app()
    with app.app_context():
        upgrade_schema()
        print("Marketplace feature schema is up to date.")
