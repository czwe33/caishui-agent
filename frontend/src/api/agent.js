import request from '@/utils/request'

const base = '/api/agents'

export const getAgentsApi = () => request({ url: base })
export const getAvailableAgentsApi = () => request({ url: base + '/available' })
export const getAgentMentionsApi = (id) => request({ url: base + '/' + id + '/mentions', silent: true })
export const getAgentModelsApi = () => request({ url: base + '/models' })
export const getConfigDraftApi = (runId) => request({ url: base + '/drafts/' + runId })
export const getAgentRevisionsApi = (id) => request({ url: base + '/' + id + '/revisions' })
export const getAgentPreviewApi = (id, delegated) => request({ url: base + '/' + id + '/preview', params: { delegated } })
export const previewAgentDraftApi = (data) => request({ url: base + '/preview', method: 'post', data })
export const getAgentImpactApi = (id, kind) => request({ url: base + (kind === 'agent' ? '/' : '/capabilities/') + id + '/impact' })
export const changeAgentStatusApi = (id, data) => request({ url: base + '/' + id + '/status', method: 'patch', data })
export const getCapabilitiesApi = () => request({ url: base + '/capabilities' })
export const getCapabilityRevisionsApi = (id) => request({ url: base + '/capabilities/' + id + '/revisions' })
export const saveAgentApi = (id, data, attachToDefault) => request({
    url: id ? base + '/' + id : base, method: id ? 'put' : 'post', data,
    params: id ? undefined : { attach_to_default: attachToDefault }
})
export const saveCapabilityApi = (id, data, attachToDefault) => request({
    url: base + '/capabilities' + (id ? '/' + id : ''), method: id ? 'put' : 'post', data,
    params: id ? undefined : { attach_to_default: attachToDefault }
})
export const changeCapabilityStatusApi = (id, data) => request({ url: base + '/capabilities/' + id, method: 'patch', data })
