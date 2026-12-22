package io.github.brocadebyte.edunexus.api.client.aiagent.fallback;

import io.github.brocadebyte.edunexus.api.client.aiagent.AiAgentClient;
import lombok.extern.slf4j.Slf4j;
import org.springframework.cloud.openfeign.FallbackFactory;
import org.springframework.stereotype.Component;

@Slf4j
@Component
public class AiAgentClientFallback implements FallbackFactory<AiAgentClient> {

    @Override
    public AiAgentClient create(Throwable cause) {
        return new AiAgentClient() {
            @Override
            public String chatText(String question) {
                return "抱歉，我无法回答你的问题";
            }

            @Override
            public String chatTextPlain(String question) {
                return chatText(question);
            }
        };
    }
}
