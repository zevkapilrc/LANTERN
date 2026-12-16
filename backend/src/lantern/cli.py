import argparse
from getpass import getpass
from uuid import UUID

from lantern.api_keys import create_project_api_key, revoke_project_api_key
from lantern.auth import associate_project_owner, create_local_user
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

    create_user = commands.add_parser(
        "create-user",
        help="Create a LANTERN login (password is prompted and never accepted as an argument)",
    )
    create_user.add_argument("--email", required=True)
    create_user.add_argument("--display-name", required=True)

    associate_owner = commands.add_parser(
        "associate-project-owner",
        help="Associate an existing project and its legacy conversations with a user",
    )
    associate_owner.add_argument("--project-id", required=True, type=UUID)
    associate_owner.add_argument("--email", required=True)

    args = parser.parse_args()
    with SessionLocal() as session:
        if args.command == "create-user":
            password = getpass("Password (12+ bytes): ")
            confirmation = getpass("Confirm password: ")
            if password != confirmation:
                parser.error("Passwords do not match.")
            try:
                user = create_local_user(session, args.email, args.display_name, password)
            except ValueError as exc:
                parser.error(str(exc))
            print(f"Created LANTERN user {user.email} ({user.id}).")
        elif args.command == "associate-project-owner":
            try:
                project = associate_project_owner(session, args.project_id, args.email)
            except ValueError as exc:
                parser.error(str(exc))
            print(f"Associated project {project.id} with owner {project.owner_id}.")
        elif args.command == "create-project-key":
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
