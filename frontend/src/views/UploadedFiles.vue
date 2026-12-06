<template>
    <el-card>
        <template #header>
            <span>我的资料</span>
        </template>

        <el-table :data="rows" v-loading="loading" row-key="id" empty-text="暂无资料">
            <el-table-column prop="original_name" label="文件名" min-width="200" show-overflow-tooltip />
            <el-table-column prop="format" label="格式" width="100" />
            <el-table-column label="上传时间" min-width="170">
                <template #default="{ row }">{{ new Date(`${row.create_time}Z`).toLocaleString('zh-CN') }}</template>
            </el-table-column>
        </el-table>
        <div class="business-pagination">
            <el-pagination v-model:current-page="params.page" :page-size="params.page_size" :total="total"
                background layout="total, prev, pager, next" @current-change="load" />
        </div>
    </el-card>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { listUploadedFilesApi } from '@/api/ai'

const params = reactive({ page: 1, page_size: 20 })
const rows = ref([])
const total = ref(0)
const loading = ref(false)
let listRequest = 0

const load = async () => {
    const request = ++listRequest
    loading.value = true
    try {
        const { data } = await listUploadedFilesApi(params)
        if (request === listRequest) {
            rows.value = data.list
            total.value = data.total
        }
    } catch {
        // 响应拦截器显示失败原因。
    } finally {
        if (request === listRequest) loading.value = false
    }
}

onMounted(load)
</script>
