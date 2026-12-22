package io.github.brocadebyte.edunexus.api.client.aiagent;

import io.github.brocadebyte.edunexus.api.client.aiagent.fallback.AiAgentClientFallback;
import org.springframework.cloud.openfeign.FeignClient;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;


@FeignClient(value = "ai-agent-service", contextId = "ai-agent", fallbackFactory = AiAgentClientFallback.class)
public interface AiAgentClient {
    @PostMapping("/chat/text")
    String chatText(@RequestBody String question);

    @PostMapping(value = "/chat/text", consumes = MediaType.TEXT_PLAIN_VALUE)
    String chatTextPlain(@RequestBody String question);
}
