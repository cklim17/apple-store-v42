from enum import StrEnum


class Permission(StrEnum):
    CATALOG_READ = "catalog.read"
    GUEST_CART = "cart.guest"
    SIGN_IN = "identity.sign_in"
    CART_READ = "cart.read"
    CART_WRITE = "cart.write"
    ORDERS_CREATE = "orders.create"
    ORDERS_READ_OWN = "orders.read_own"
    ORDERS_PAY_OWN = "orders.pay_own"
    ORDERS_CANCEL_OWN = "orders.cancel_own"
    UI_ADMIN_PANEL = "ui.admin_panel"
    CATALOG_MANAGE = "catalog.manage"
    ORDERS_READ_ALL = "orders.read_all"
    ORDERS_MANAGE = "orders.manage"
    USERS_MANAGE = "users.manage"
    INTEGRATIONS_READ = "integrations.read"
    INTEGRATIONS_RETRY = "integrations.retry"
    REFUNDS_RETRY = "refunds.retry"
    GRAFANA_VIEW = "observability.grafana_view"


PUBLIC = frozenset({
    Permission.CATALOG_READ, Permission.GUEST_CART, Permission.SIGN_IN,
})
CUSTOMER = PUBLIC | {
    Permission.CART_READ, Permission.CART_WRITE, Permission.ORDERS_CREATE,
    Permission.ORDERS_READ_OWN, Permission.ORDERS_PAY_OWN, Permission.ORDERS_CANCEL_OWN,
}
ROLE_PERMISSIONS = {
    "anonymous": PUBLIC,
    "customer": CUSTOMER,
    "admin": CUSTOMER | {
        Permission.UI_ADMIN_PANEL, Permission.CATALOG_MANAGE,
        Permission.ORDERS_READ_ALL, Permission.ORDERS_MANAGE, Permission.USERS_MANAGE,
        Permission.INTEGRATIONS_READ, Permission.INTEGRATIONS_RETRY,
        Permission.REFUNDS_RETRY, Permission.GRAFANA_VIEW,
    },
}


def permissions_for(role: str) -> frozenset[Permission]:
    return ROLE_PERMISSIONS.get(role, frozenset())
