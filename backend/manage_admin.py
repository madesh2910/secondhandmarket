import argparse
import sys

from app import create_app
from extensions import db
from models import User


def main():
    parser = argparse.ArgumentParser(
        description="Promote an existing marketplace account to administrator."
    )
    parser.add_argument("action", choices=("promote",))
    parser.add_argument("email")
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        user = User.query.filter_by(email=args.email.strip().lower()).first()
        if not user:
            print("No registered account matches that email.", file=sys.stderr)
            return 1

        if user.role != "ADMIN":
            user.role = "ADMIN"
            db.session.commit()

    print("Administrator role is ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
