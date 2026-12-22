package io.github.brocadebyte.edunexus.learning.service.impl;

import cn.hutool.core.util.StrUtil;
import io.github.brocadebyte.edunexus.api.client.aiagent.AiAgentClient;
import io.github.brocadebyte.edunexus.common.utils.UserContext;
import io.github.brocadebyte.edunexus.learning.domain.dto.ReplyDTO;
import io.github.brocadebyte.edunexus.learning.domain.po.InteractionQuestion;
import io.github.brocadebyte.edunexus.learning.domain.vo.ReplyVO;
import io.github.brocadebyte.edunexus.learning.service.AIService;
import io.github.brocadebyte.edunexus.learning.service.IInteractionReplyService;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Async;
import org.springframework.stereotype.Service;

@Slf4j
@Service
@RequiredArgsConstructor
public class AIServiceImpl implements AIService {
    @Value("${edunexus.ai.user-id:9999}")
    private Long aiUserId;
    private final AiAgentClient aiAgentClient;
    private final IInteractionReplyService iInteractionReplyService;

    @Async
    @Override
    public void autoReply(InteractionQuestion interactionQuestion) {
        // 构建包含完整问题信息的查询模板（标题+描述）
        String question = StrUtil.format("""
                这是一个学生提出的问题，请以专业的角度进行回答，不要随意编造。
                标题：{} 。
                描述：{} 。""", interactionQuestion.getTitle(), interactionQuestion.getDescription());
        // 设置当前用户id，否在会出现401错误
        UserContext.setUser(interactionQuestion.getUserId());
        try {
        // 调用AI文本生成服务获取专业回答
            // Keep the original Java Spring AI call for rollback:
            // String reply = aiAgentClient.chatText(question);
            // Use the plain-text endpoint provided by edunexus-ai-agent.
            String reply = aiAgentClient.chatTextPlain(question);
            if (StrUtil.isBlank(reply)) {
                log.warn("edunexus-ai-agent returned an empty reply, questionId={}", interactionQuestion.getId());
                return;
            }
        // 构建系统自动回复数据对象
            ReplyDTO replyDTO = ReplyDTO.builder()
                .userId(aiUserId)          // 固定系统用户ID
                .content(reply)         // AI生成的回复内容
                .anonymity(false)       // 明确显示系统回复身份
                .questionId(interactionQuestion.getId())  // 关联原始问题ID
                .isStudent(false)       // 标记为非学生回复
                .build();
        // 持久化存储生成的回复
            this.iInteractionReplyService.saveReply(replyDTO);
        } finally {
            UserContext.removeUser();
        }
    }
}
