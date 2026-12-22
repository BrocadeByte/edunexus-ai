package io.github.brocadebyte.edunexus.message.service;

import io.github.brocadebyte.edunexus.message.domain.dto.UserInboxDTO;
import io.github.brocadebyte.edunexus.message.domain.dto.UserInboxFormDTO;
import io.github.brocadebyte.edunexus.api.dto.user.UserDTO;
import io.github.brocadebyte.edunexus.message.domain.query.UserInboxQuery;
import io.github.brocadebyte.edunexus.common.domain.dto.PageDTO;
import io.github.brocadebyte.edunexus.message.domain.po.NoticeTemplate;
import io.github.brocadebyte.edunexus.message.domain.po.UserInbox;
import com.baomidou.mybatisplus.extension.service.IService;

import java.util.List;

/**
 * <p>
 * 用户通知记录 服务类
 * </p>
 *
 * @author 虎哥
 * @since 2022-08-19
 */
public interface IUserInboxService extends IService<UserInbox> {

    void saveNoticeToInbox(NoticeTemplate noticeTemplate, List<UserDTO> users);

    PageDTO<UserInboxDTO> queryUserInBoxesPage(UserInboxQuery query);

    Long sentMessageToUser(UserInboxFormDTO userInboxFormDTO);
}
