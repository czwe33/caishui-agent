"""为已有用户设置登录密码和角色。"""

import argparse
from getpass import getpass

from app.common.constants import ADMIN_ONLY_PERMISSIONS, ROLE_ADMIN, USER_ROLES
from app.common.exceptions import BusinessException
from app.database import SessionLocal, init_db
from app.services.user_service import get_current_user
from app.utils.password import hash_password


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("user_id", help="已有用户编号，例如 U001")
    parser.add_argument("--role", choices=USER_ROLES, help="修改账号角色")
    args = parser.parse_args()
    init_db()
    with SessionLocal() as db:
        try:
            user = get_current_user(db, args.user_id)
        except BusinessException as exc:
            parser.error(exc.message)
        password = getpass("新密码（至少 8 个字符）：")
        if not 8 <= len(password) <= 256 or password.isspace() or password != getpass("确认新密码："):
            parser.error("密码不符合长度要求或两次输入不一致")
        user.hashed_password = hash_password(password)
        if args.role:
            user.role = args.role
            if args.role != ROLE_ADMIN:
                grants = {company_id: sorted(set(values) - ADMIN_ONLY_PERMISSIONS)
                          for company_id, values in user.permissions.items()}
                user.permissions = {company_id: values for company_id, values in grants.items() if values}
        db.commit()
        print(f"账号 {user.id} 已设置密码，当前角色为 {user.role}。")


if __name__ == "__main__":
    main()
