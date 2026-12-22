package io.github.brocadebyte.edunexus.learning.service.impl;

import io.github.brocadebyte.edunexus.api.client.aiagent.AiAgentClient;
import io.github.brocadebyte.edunexus.common.utils.UserContext;
import io.github.brocadebyte.edunexus.learning.domain.dto.ReplyDTO;
import io.github.brocadebyte.edunexus.learning.domain.po.InteractionQuestion;
import io.github.brocadebyte.edunexus.learning.service.IInteractionReplyService;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.test.util.ReflectionTestUtils;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class AIServiceImplTest {

    @AfterEach
    void clearUserContext() {
        UserContext.removeUser();
    }

    @Test
    void shouldSavePythonPlainTextAsSystemReply() {
        AiAgentClient aiAgentClient = mock(AiAgentClient.class);
        IInteractionReplyService replyService = mock(IInteractionReplyService.class);
        AIServiceImpl service = new AIServiceImpl(aiAgentClient, replyService);
        ReflectionTestUtils.setField(service, "aiUserId", 9999L);
        InteractionQuestion question = new InteractionQuestion()
                .setId(100L)
                .setUserId(7L)
                .setTitle("Java generics")
                .setDescription("What is type erasure?");
        when(aiAgentClient.chatTextPlain(contains("Java generics"))).thenReturn("Type erasure is how Java implements generics.");

        service.autoReply(question);

        ArgumentCaptor<ReplyDTO> captor = ArgumentCaptor.forClass(ReplyDTO.class);
        verify(replyService).saveReply(captor.capture());
        ReplyDTO reply = captor.getValue();
        assertEquals(9999L, reply.getUserId());
        assertEquals(100L, reply.getQuestionId());
        assertEquals("Type erasure is how Java implements generics.", reply.getContent());
        assertFalse(reply.getAnonymity());
        assertFalse(reply.getIsStudent());
        assertNull(UserContext.getUser());
    }

    @Test
    void shouldNotSaveEmptyPythonReply() {
        AiAgentClient aiAgentClient = mock(AiAgentClient.class);
        IInteractionReplyService replyService = mock(IInteractionReplyService.class);
        AIServiceImpl service = new AIServiceImpl(aiAgentClient, replyService);
        InteractionQuestion question = new InteractionQuestion()
                .setId(101L)
                .setUserId(8L)
                .setTitle("Empty reply")
                .setDescription("test");
        when(aiAgentClient.chatTextPlain(contains("Empty reply"))).thenReturn("  ");

        service.autoReply(question);

        verify(replyService, never()).saveReply(any());
        assertNull(UserContext.getUser());
    }
}
