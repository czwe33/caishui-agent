<template>
    <div class="amount-summary" v-loading="loading" aria-label="当前查询范围金额汇总">
        <div v-for="item in items" :key="item.key" class="amount-card">
            <div class="amount-label">{{ item.label }}（元）</div>
            <div class="amount-value">{{ formatAmount(data?.[item.key]) }}</div>
        </div>
    </div>
</template>

<script setup>
import { formatAmount } from '@/utils/business'

defineProps({ data: { type: Object, default: null }, loading: Boolean })
const items = [
    { key: 'invoice_total', label: '发票总额' },
    { key: 'bank_income_total', label: '银行收入' },
    { key: 'bank_expense_total', label: '银行支出' }
]
</script>

<style scoped>
.amount-summary {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 12px;
    margin: 16px 0;
}
.amount-card {
    background: var(--workspace-paper);
    border: 1px solid var(--workspace-line);
    border-radius: 6px;
    padding: 14px 16px;
}
.amount-label {
    color: var(--workspace-muted);
    font-size: 13px;
    margin-bottom: 8px;
}
.amount-value {
    color: var(--workspace-accent);
    font-size: 23px;
    font-weight: 600;
    overflow-wrap: anywhere;
    font-variant-numeric: tabular-nums;
}
@media (max-width: 760px) {
    .amount-summary {
        grid-template-columns: 1fr;
    }
}
</style>
