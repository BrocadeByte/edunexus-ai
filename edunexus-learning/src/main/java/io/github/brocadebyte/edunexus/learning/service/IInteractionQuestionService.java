package io.github.brocadebyte.edunexus.learning.service;

import com.baomidou.mybatisplus.extension.service.IService;
import io.github.brocadebyte.edunexus.common.domain.dto.PageDTO;
import io.github.brocadebyte.edunexus.learning.domain.dto.QuestionFormDTO;
import io.github.brocadebyte.edunexus.learning.domain.po.InteractionQuestion;
import io.github.brocadebyte.edunexus.learning.domain.query.QuestionAdminPageQuery;
import io.github.brocadebyte.edunexus.learning.domain.query.QuestionPageQuery;
import io.github.brocadebyte.edunexus.learning.domain.vo.QuestionAdminVO;
import io.github.brocadebyte.edunexus.learning.domain.vo.QuestionVO;

/**
 * <p>
 * 互动提问的问题表 服务类
 * </p>
 *
 * @author 虎哥
 */
public interface IInteractionQuestionService extends IService<InteractionQuestion> {

    InteractionQuestion saveQuestion(QuestionFormDTO questionDTO);

    PageDTO<QuestionVO> queryQuestionPage(QuestionPageQuery query);

    QuestionVO queryQuestionById(Long id);

    PageDTO<QuestionAdminVO> queryQuestionPageAdmin(QuestionAdminPageQuery query);

    QuestionAdminVO queryQuestionByIdAdmin(Long id);

    void hiddenQuestion(Long id, Boolean hidden);

    void updateQuestion(Long id, QuestionFormDTO questionDTO);

    void deleteById(Long id);
}
