import argparse
from uuid import UUID

from lantern.api_keys import create_project_api_key, revoke_project_api_key
from lantern.db import SessionLocal


def main() -> None:
    parser = argparse.ArgumentParser(prog="lantern")
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser(
        "create-project-key", help="Create a project-scoped key (shown only once)"
    )
    create.add_argument("--project-id", required=True, type=UUID)
    create.add_argument("--name", required=True)
    create.add_argument("--expires-in-days", type=int)

    revoke = commands.add_parser("revoke-project-key", help="Revoke a project API key")
    revoke.add_argument("--key-id", required=True, type=UUID)

    args = parser.parse_args()
    with SessionLocal() as session:
        if args.command == "create-project-key":
            key, token = create_project_api_key(
                session,
                args.project_id,
                args.name,
                expires_in_days=args.expires_in_days,
            )
            print(f"Key ID: {key.id}")
            print("Copy this key now; it cannot be retrieved again:")
            print(token)
        elif not revoke_project_api_key(session, args.key_id):
            parser.error("API key not found.")
        else:
            print(f"Revoked project API key {args.key_id}.")


if __name__ == "__main__":
    main()
