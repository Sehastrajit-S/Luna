# Backend services

Put shared backend behavior in the package that owns it. App-specific code lives in [apps](../apps/), managed providers in [plugins](../plugins/), and scheduled job registration and worker lifecycle in [runtime](../runtime/).

| To change | Start here |
| --- | --- |
| Conversation history, prompts, and chat stages | [conversation](conversation/), [chat_pipeline](chat_pipeline/) |
| Assistant planning, tool calls, and skills | [agents](agents/), [agent_loop](agent_loop/), [tool_runner](tool_runner/), [skill_runtime](skill_runtime/) |
| Memory, documents, and research | [memory_manager](memory_manager/), [knowledge](knowledge/), [research](research/) |
| Browser or desktop actions | [browser](browser/), [app_launcher](app_launcher/), [system_controls](system_controls/) |
| Screen, camera, location, and what the user is doing | [perception](perception/), [location](location/), [activity](activity/), [state_engine](state_engine/) |
| Away mode, messages, or work integrations | [away](away/), [channels](channels/), [work_integrations](work_integrations/), [workspace_integrations](workspace_integrations/) |
| Voice, music, and app widgets | [voice](voice/), [media](media/), [hud](hud/), [dashboard](dashboard/) |
| Access, workspace files, and persistence | [access](access/), [workspaces](workspaces/), [persistence](persistence/) |
| Diagnostics, training data, or model providers | [diagnostics](diagnostics/), [training](training/), [llm](llm/) |
