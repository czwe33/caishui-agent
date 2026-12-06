export function getIssueCompanies(issues) {
    return [...new Map(issues.map((item) => [item.company_id, item.company_name]))]
        .sort(([left], [right]) => left.localeCompare(right))
}

export function getIssueMonths(issues) {
    return [...new Set(issues.map((item) => item.month))].sort().reverse()
}

export function matchesIssueScope(row, filters) {
    return (!filters.companyId || row.company_id === filters.companyId)
        && (!filters.month || row.month === filters.month)
}
