import { defineStore } from 'pinia'
import { ref } from 'vue'

export const useUserSettings = defineStore('userSettings', () => {
    const localModel = ref('')
    const useRemote = ref(false)
    const remoteConfigId = ref(null)

    function setLocalModel(model) {
        localModel.value = model
        useRemote.value = false
    }

    function setRemote(configId) {
        remoteConfigId.value = configId
        useRemote.value = true
    }

    return { localModel, useRemote, remoteConfigId, setLocalModel, setRemote }
})