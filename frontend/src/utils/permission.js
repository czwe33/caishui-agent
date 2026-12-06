import { ROLE_ADMIN } from './constants'

export function canManageAgents(user) {
    return user?.role === ROLE_ADMIN || user?.can_manage_agents === true
}

export function getCompanyPermissions(user, companyId) {
    const value = user?.permissions?.[companyId]
    return Array.isArray(value) ? value : []
}

export function hasCompanyPermission(user, companyId, code) {
    return getCompanyPermissions(user, companyId).includes(code)
}
